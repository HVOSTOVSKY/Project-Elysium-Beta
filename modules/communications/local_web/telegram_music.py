"""Derive the personal music library recipient and scope from verified initData."""
from __future__ import annotations

import base64
import io
import re
import uuid
import wave
from pathlib import Path
from typing import Any

from ely.core.creative import creative


def _track(job: dict) -> dict:
    public = {k: job[k] for k in ('id', 'status', 'phase', 'caption', 'seconds', 'duration',
                                  'bpm', 'keyscale', 'seed', 'created', 'steps', 'sampler', 'lyrics',
                                  'midi_status', 'stem_status', 'source') if k in job}
    public['position'] = creative.position(job['id'])
    public['reference'] = job.get('operation') == 'upload'
    public['exports'] = [k for k in ('midi', 'audio_midi') if job.get(k)]
    public['exports'].extend(row['name'] for row in job.get('stems', []))
    if job.get('score_warnings'):
        public['warning'] = 'Разбор записи неточный. Сравни мелодию с оригиналом.'
    if job.get('status') == 'failed':
        public['message'] = 'Не удалось собрать трек. Проверь параметры или попробуй позже.'
    return public

def _own(ace, scope: str, ident: str, *, reference=False) -> dict:
    if re.fullmatch(r'ace[0-9a-f]{20}', ident):
        try:
            job = ace.get(ident)
        except ValueError:
            job = {}
        if job.get('scope') == scope and job.get('id') == ident and (reference or job.get('operation') != 'upload'):
            return job
    raise PermissionError('Трек недоступен')

def _audio(ace, scope: str, data: dict) -> Path:
    job = _own(ace, scope, str(data.get('id')))
    if job['status'] != 'complete':
        raise ValueError('Трек ещё не готов')
    return ace.listening_file(job['id'], soft=data.get('soft') is True)

def _upload(ace, scope, data):
    raw = base64.b64decode(str(data.get("audio") or ""), validate=True)
    try:
        with wave.open(io.BytesIO(raw)) as stream:
            if (stream.getsampwidth() != 2 or stream.getnchannels() != 1 or stream.getframerate() != 24000
                    or not 24000 <= stream.getnframes() <= 24000 * 300):
                raise ValueError("Выбери от 1 до 300 секунд музыки")
            pcm = stream.readframes(stream.getnframes())
            if len(pcm) != stream.getnframes() * 2:
                raise ValueError("Запись неполная")
    except (EOFError, wave.Error) as exc:
        raise ValueError("Нужна запись WAV") from exc
    folder = ace.folder / "references"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"ref-{uuid.uuid4().hex}.wav"
    with wave.open(str(target), "wb") as out:
        out.setparams((1, 2, 24000, 0, "NONE", ""))
        out.writeframes(pcm)
    try:
        return _track(ace.upload(target, scope=scope))
    except Exception:
        target.unlink(missing_ok=True)
        raise

class TelegramMusic:
    _vs_file: Any
    app: Any
    plugin_of: Any
    _own_picture: Any
    _scope_of: Any

    def telegram_music(self, auth: dict, data: dict) -> dict:
        plug = self.plugin_of('music')
        plug._ace_ready()
        ace = plug.ace
        scope = self._scope_of(auth)
        action = data.get('action')
        if action == 'upload':
            if not auth.get('owner'):
                raise PermissionError('Загрузка исходников доступна владельцу')
            return _upload(ace, scope, data)
        if action in ('midi', 'audio_midi', 'stems', 'retake'):
            ident = _own(ace, scope, str(data.get('id')))['id']
            if action == 'stems':
                return _track(ace.separate_stems(ident))
            if action == 'retake':
                return _track(ace.retake(ident, float(str(data.get('seconds')))))
            return _track(ace.start_midi(ident, audio=action == 'audio_midi'))
        if action == 'list':
            tracks = [_track(j) for j in ace.list() if j.get('scope') == scope
                      and (auth.get('owner') or j.get('operation') != 'upload') and j.get('music', True)]
            return {'tracks': tracks}
        if action == 'measure':
            job = _own(ace, scope, str(data.get('id')))
            return ace.measure_audio(job['id'], soft=data.get('soft') is True)
        if action == 'play':
            path = _audio(ace, scope, data)
            return {'audio': base64.b64encode(path.read_bytes()).decode('ascii')}
        if action in ('cover', 'stop'):
            source = _own(ace, scope, str(data.get('id')), reference=action == 'cover' and auth.get('owner'))
            if action == 'stop':
                return _track(ace.stop(source['id']))
        elif action != 'generate':
            raise ValueError('Нет такого действия')
        values: dict[str, Any] = {k: str(data[k]).strip() for k in ('caption', 'lyrics', 'bpm', 'seed')
                  if data.get(k) not in (None, '')}
        values.update(abc=True, sampler=str(data.get('sampler', 'midpoint')),
                      steps=str(data.get('steps', 16)), redo=str(data.get('redo', 16)))
        if not values.get('caption'):
            raise ValueError('Опиши стиль музыки')
        with ace.lock:
            if action == 'cover':
                values['preserve_score'] = data.get('custom') is not True
                values['from_audio'] = data.get('from_audio') is True or source.get('operation') == 'upload'
                return _track(ace.cover(source['id'], values['caption'], values.get('seed', ''), options=values))
            duration = '' if data.get('duration') is None else str(data['duration']).strip().lower()
            if duration not in ('', 'auto', 'авто'):
                if not duration.isdecimal() or len(duration) > 3 or not 1 <= int(duration) <= 600:
                    raise ValueError('Укажи от 1 до 600 секунд или выбери «Авто»')
                values['duration'] = int(duration)
            return _track(ace.start(values, scope=scope))

    def telegram_share(self, auth: dict, data: dict) -> dict:
        if data.get('kind') == 'image':
            path = self._own_picture(auth, str(data.get('path') or ''))
        elif data.get('kind') == 'voice' and auth.get('owner'):
            path = self._vs_file(str(data.get('id')))
        elif data.get('kind') == 'export':
            ace = self.plugin_of('music').ace
            job = _own(ace, self._scope_of(auth), str(data.get('id')))
            names = {row['name']: row['path'] for row in job.get('stems', [])}
            names.update({k: job[k] for k in ('midi', 'audio_midi') if job.get(k)})
            path = Path(names.get(str(data.get('part')), ''))
            if not path.is_file() or path.is_symlink() or not path.resolve().is_relative_to(ace.folder.resolve()):
                raise ValueError('Файл недоступен')
            if path.stat().st_size > 49_000_000:
                raise ValueError('Файл слишком большой для бота. Забери его в Desktop.')
        elif data.get('kind') == 'music':
            path = _audio(self.plugin_of('music').ace, self._scope_of(auth), data)
        else:
            raise ValueError('Неизвестный тип файла')
        channel = self.app.registry.channels.get('telegram')
        if not channel or not channel.bot:
            raise ValueError('Бот сейчас недоступен')
        try:
            channel.bot.send_file(int(auth['user']['id']), path)
        except (OSError, RuntimeError) as error:
            raise ValueError('Не удалось подтвердить отправку. Проверь личный чат с Элизой.') from error
        return {'sent': True}
