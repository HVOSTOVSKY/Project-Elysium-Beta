'Elysium'
import ast
import hashlib
import json
import re
import shutil
import subprocess
import tomllib


def check(path, text):
    result = {'path': str(path), 'text_hash': hashlib.sha256(text.encode()).hexdigest(),
              'status': 'valid', 'diagnostics': []}
    line, column, message = 1, 1, ''
    try:
        if path.suffix == '.py':
            ast.parse(text, filename=str(path))
        elif path.suffix == '.json':
            json.loads(text)
        elif path.suffix == '.toml':
            tomllib.loads(text)
        elif path.suffix in ('.js', '.mjs', '.cjs'):
            node = shutil.which('node')
            if not node:
                return {**result, 'status': 'unavailable'}
            command = [node, '--check']
            if path.suffix != '.cjs':
                command += ['--input-type=module']
            got = subprocess.run(command, input=text, capture_output=True, text=True, timeout=5)
            if got.returncode:
                output = got.stderr.splitlines()
                location = next((i for i, value in enumerate(output) if re.search(r'\[stdin\]:(\d+)', value)), None)
                if location is not None:
                    line = int(re.search(r':(\d+)', output[location])[1])
                    if len(output) > location + 2:
                        column = max(1, output[location + 2].find('^') + 1)
                message = next((value for value in output if 'SyntaxError:' in value), got.stderr[-400:])
        else:
            return {**result, 'status': 'unsupported'}
    except SyntaxError as error:
        line, column, message = error.lineno or 1, error.offset or 1, error.msg
    except json.JSONDecodeError as error:
        line, column, message = error.lineno, error.colno, error.msg
    except tomllib.TOMLDecodeError as error:
        message = str(error)
        match = re.search(r'line (\d+), column (\d+)', message)
        if match:
            line, column = map(int, match.groups())
        else:
            line, column = len(text.split('\n')), len(text.rsplit('\n', 1)[-1]) + 1
    except (OSError, subprocess.TimeoutExpired) as error:
        return {**result, 'status': 'unavailable', 'detail': str(error)}
    if message:
        result.update(status='invalid', diagnostics=[{'line': line, 'column': column,
                                                      'message': message[:600]}])
    return result
