"""Handle local chat uploads as one short-lived turn."""

import base64
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from .core.documents import DOCUMENT_SUFFIXES, read_attachment
from .core.upload_controls import CONTROLS as CONTROLS
from .core.upload_controls import (
    COUNT,
    IMAGE,
    PICKER,
    PICTURES,
    TOTAL,
)
from .core.upload_controls import STYLE as STYLE
from .core.upload_controls import TRAY as TRAY
from .core.vision import draw_from_image, picture_mime, turn_photos

BODY_LIMIT = 4 * ((TOTAL + 2) // 3) + 256 * 1024


class InvalidUpload(ValueError):
    pass


class VisionDisabled(InvalidUpload):
    pass


def _decode(files):
    if not isinstance(files, list) or not 1 <= len(files) <= COUNT:
        raise InvalidUpload
    remaining = TOTAL
    for record in files:
        if not isinstance(record, dict):
            raise InvalidUpload
        name, data = record.get("name"), record.get("data")
        if (not isinstance(name, str) or not 1 <= len(name) <= 255
                or "/" in name or "\\" in name or not name.isprintable()
                or not isinstance(data, str) or not data):
            raise InvalidUpload
        suffix = Path(name).suffix.lower()
        if suffix not in PICTURES and suffix not in DOCUMENT_SUFFIXES:
            raise InvalidUpload
        cap = min(IMAGE, remaining) if suffix in PICTURES else remaining
        if len(data) > 4 * ((cap + 2) // 3):
            raise InvalidUpload
        try:
            blob = base64.b64decode(data, validate=True)
        except ValueError as error:
            raise InvalidUpload from error
        if not 0 < len(blob) <= cap:
            raise InvalidUpload
        if suffix in PICTURES and picture_mime(blob) != PICTURES[suffix]:
            raise InvalidUpload
        remaining -= len(blob)
        yield suffix, blob


def document_reference(paths, ui, available):
    """Build a bounded reference for one turn without changing the stored message."""
    if not paths:
        return ""
    header, notice = ui["document_content"], ui["document_cut"]
    limit = min(12000, available - len(paths) * (len(header) + len(notice) + 8)) // len(paths)
    if limit < 1:
        raise InvalidUpload
    parts = []
    for path in paths:
        try:
            text = read_attachment(path, path.suffix.lower(), limit=limit)
        except (OSError, ValueError) as error:
            raise InvalidUpload from error
        if not text[:limit].strip():
            raise InvalidUpload
        parts.extend([header, text[:limit]])
        if len(text) > limit:
            parts.append(notice)
    return "\n\n".join(parts)


@dataclass
class Upload:
    text: str
    pictures: list
    reference: str = ""
    edit: bool = False
    names: tuple[str, ...] = ()

    @contextmanager
    def sources(self, registry, scope):
        with TemporaryDirectory(prefix="ely-upload-") as folder:
            paths = []
            for index, (suffix, blob) in enumerate(self.pictures):
                path = Path(folder) / f"{index}{suffix}"
                path.write_bytes(blob)
                paths.append(path)
            with turn_photos(registry, scope, paths):
                yield

    def ask(self, agent, app):
        if self.edit:
            with self.sources(app.registry, agent.scope):
                return agent.ask(self.text, reference=self.reference)
        images = []
        for suffix, blob in self.pictures:
            encoded = base64.b64encode(blob).decode("ascii")
            images.append({"type": "image_url",
                           "image_url": {"url": f"data:{PICTURES[suffix]};base64,{encoded}"}})
        if images and app.model_for("vision") is not app.llm:
            from .core.loop import Turn
            from .i18n import pack
            labels = pack(app.cfg.locale)
            text = "\n\n".join(filter(None, (self.text, self.reference)))
            response = app.model_for("vision").chat([
                {"role": "system", "content": labels["prompt"]["soul"]},
                {"role": "user", "content": [{"type": "text", "text": text}, *images]},
            ], preset="chat")
            return Turn(text=response.content or labels["ui"]["error"])
        return agent.ask(self.text, reference=self.reference, images=images or None)


def reply(chat, data):
    upload = prepare(chat, data)
    if isinstance(upload, str):
        return upload
    if upload.edit:
        with upload.sources(chat.app.registry, "default"):
            return chat.reply("default", upload.text + "\n\n" + upload.reference, local=True, dictated=True)
    return chat.reply("default", upload.text, local=True, reference=upload.reference,
                      photo=[blob for _, blob in upload.pictures] or None, dictated=True)


def prepare(chat, data):
    text = data.get("text", "")
    if not isinstance(text, str) or len(text) > 16000:
        raise InvalidUpload
    text = text.strip()
    registry = chat.app.registry
    with TemporaryDirectory(prefix="ely-upload-") as folder:
        documents, pictures = [], []
        for index, (suffix, blob) in enumerate(_decode(data.get("files"))):
            if suffix in PICTURES:
                pictures.append((suffix, blob))
            else:
                path = Path(folder) / f"{index}{suffix}"
                path.write_bytes(blob)
                documents.append(path)
        if pictures and not documents and "imagine" in registry.tools and draw_from_image(text):
            reference = chat.labels["prompt"]["edit_references"].format(count=len(pictures))
            if len(text) + len(reference) + 2 > 16000:
                raise InvalidUpload
            return Upload(text, pictures, reference, edit=True)
        if pictures and not chat.app.cfg.model.vision:
            return chat.ui["vision_disabled"]
        if not text:
            text = chat.ui["describe_photo" if pictures else "describe_document"]
        reference = document_reference(documents, chat.ui, 16000 - len(text))
        return Upload(text, pictures, reference)


SCRIPT = "{\n" + PICKER + """
async function upload(text){
  const batch=files;
  const payload={text,files:await Promise.all(batch.map(readFile))};
  const response=await fetch('/attachments',{method:'POST',headers:{'Content-Type':'application/json','X-Session':secret},body:JSON.stringify(payload)});
  const result=await response.json();
  if(!response.ok){info.textContent=result.reply||'@error@';return}
  show(text,true);
  chat.lastElementChild.append(sentFiles(batch));
  previous?.remove();
  previous=reuseButton(batch);
  attach.after(previous);
  show(result.reply);
  files=[];
  box.value='';
  redraw();
}
const plain=q('form').onsubmit;
q('form').onsubmit=async e=>{
  info.textContent='';
  if(!files.length)return plain(e);
  e.preventDefault();
  if(send.disabled)return;
  send.disabled=box.disabled=attach.disabled=true;
  for(const item of tray.querySelectorAll('button'))item.disabled=true;
  statusText.textContent='@wait@';
  try{await upload(box.value.trim())}
  catch{info.textContent='@error@'}
  finally{
    send.disabled=box.disabled=attach.disabled=false;
    for(const item of tray.querySelectorAll('button'))item.disabled=false;
    statusText.textContent='@ready@';
    box.focus();
  }
};
}
"""
