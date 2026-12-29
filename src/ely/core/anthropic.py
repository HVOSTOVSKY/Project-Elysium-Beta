"""Messages API translation with image, tool, structured and streamed replies."""

import json
import re


def blocks(content):
    if isinstance(content, str):
        return [{"type": "text", "text": content}] if content.strip() else []
    result = []
    for item in content or []:
        if item["type"] == "text":
            if item["text"].strip():
                result.append({"type": "text", "text": item["text"]})
        elif item["type"] == "image_url":
            url = item["image_url"]["url"]
            match = re.fullmatch(
                r"data:(image/(?:jpeg|png|webp|gif));base64,([A-Za-z0-9+/=]+)", url
            )
            if not match:
                raise ValueError("Expected inline image")
            result.append(
                {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": match[1],
                        "data": match[2],
                    },
                }
            )
        else:
            raise ValueError("Unsupported content block")
    return result


def request(body):
    messages = []
    out = {
        "model": body["model"],
        "messages": messages,
        "max_tokens": body["max_tokens"],
    }
    for item in body["messages"]:
        role = item["role"]
        if role == "system":
            out["system"] = item["content"]
            continue
        if role == "tool":
            role = "user"
            parts = [
                {
                    "type": "tool_result",
                    "tool_use_id": item["tool_call_id"],
                    "content": item["content"] or "(empty)",
                }
            ]
        else:
            parts = blocks(item.get("content"))
            for call in item.get("tool_calls") or []:
                fn = call["function"]
                args = fn.get("arguments") or "{}"
                parts.append(
                    {
                        "type": "tool_use",
                        "id": call["id"],
                        "name": fn["name"],
                        "input": json.loads(args) if isinstance(args, str) else args,
                    }
                )
        if not parts:
            continue
        if messages and messages[-1]["role"] == role:
            messages[-1]["content"].extend(parts)
        else:
            messages.append({"role": role, "content": parts})
    if body.get("tools") and body.get("tool_choice") != "none":
        out["tools"] = [
            {
                "name": f["name"],
                "description": f.get("description", ""),
                "input_schema": f.get("parameters")
                or {"type": "object", "properties": {}},
            }
            for f in (tool["function"] for tool in body["tools"])
        ]
        choice = body.get("tool_choice", "auto")
        out["tool_choice"] = (
            {"type": "tool", "name": choice["function"]["name"]}
            if isinstance(choice, dict)
            else {"type": "any" if choice == "required" else "auto"}
        )
    fmt = body.get("response_format", {})
    if fmt.get("type") == "json_schema":
        out["output_config"] = {
            "format": {"type": "json_schema", "schema": fmt["json_schema"]["schema"]}
        }
    if body.get("stop"):
        out["stop_sequences"] = (
            [body["stop"]] if isinstance(body["stop"], str) else body["stop"]
        )
    return out


def completion(data):
    msg = {"content": "", "tool_calls": []}
    for block in data["content"]:
        if block["type"] == "text":
            msg["content"] += block["text"]
        if block["type"] == "tool_use":
            msg["tool_calls"].append(
                {
                    "id": block["id"],
                    "function": {
                        "name": block["name"],
                        "arguments": json.dumps(block["input"]),
                    },
                }
            )
    usage = data.get("usage", {})
    prompt = sum(
        usage.get(k, 0)
        for k in (
            "input_tokens",
            "cache_read_input_tokens",
            "cache_creation_input_tokens",
        )
    )
    output = usage.get("output_tokens", 0)
    reason = data.get("stop_reason")
    return {
        "choices": [
            {
                "message": msg,
                "finish_reason": {"tool_use": "tool_calls", "max_tokens": "length"}.get(
                    reason, "stop"
                ),
            }
        ],
        "usage": {
            "prompt_tokens": prompt,
            "completion_tokens": output,
            "total_tokens": prompt + output,
        },
    }


def events(lines, on_delta):
    parts = {}
    args = {}
    message = {"usage": {}}
    for line in lines:
        if not line.startswith("data:"):
            continue
        event = json.loads(line[5:])
        kind = event["type"]
        i = event.get("index")
        if kind == "message_start":
            message["usage"].update(event["message"].get("usage", {}))
        elif kind == "content_block_start":
            parts[i] = event["content_block"]
        elif kind == "content_block_delta":
            delta = event["delta"]
            if "text" in delta:
                parts[i]["text"] += delta["text"]
                on_delta(delta["text"])
            if "partial_json" in delta:
                args[i] = args.get(i, "") + delta["partial_json"]
        elif kind == "message_delta":
            message.update(event["delta"])
            message["usage"].update(event.get("usage", {}))
        elif kind == "message_stop":
            for index, raw in args.items():
                parts[index]["input"] = json.loads(raw or "{}")
            message["content"] = [parts[index] for index in sorted(parts)]
            return completion(message)
        elif kind == "error":
            raise ConnectionError("Messages stream failed")
    raise ConnectionError("Incomplete Messages stream")
