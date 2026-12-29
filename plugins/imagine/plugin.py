"""Queue a standard checkpoint workflow, then retrieve scoped output references."""

import json
import re
import secrets

from ely.core.http import get_json, post_json
from ely.core.scope import current_scope
from ely.dependencies import comfy
from ely.kernel import Plugin, Risk, tool


def node(kind, **values):
    return {"class_type": kind, "inputs": values}


def workflow(prompt, model, seed):
    return {
        "1": node("CheckpointLoaderSimple", ckpt_name=model),
        "2": node("CLIPTextEncode", text=prompt, clip=["1", 1]),
        "3": node("CLIPTextEncode", text="blurry, watermark", clip=["1", 1]),
        "4": node("EmptyLatentImage", width=768, height=768, batch_size=1),
        "5": node(
            "KSampler",
            model=["1", 0],
            positive=["2", 0],
            negative=["3", 0],
            latent_image=["4", 0],
            seed=seed,
            steps=24,
            cfg=6.5,
            sampler_name="euler",
            scheduler="normal",
            denoise=1.0,
        ),
        "6": node("VAEDecode", samples=["5", 0], vae=["1", 2]),
        "7": node("SaveImage", images=["6", 0], filename_prefix="Elysium"),
    }


class Imagine(Plugin):
    def setup(self, ctx):
        opts = ctx.cfg.raw_sections.get("comfyui", {})
        self.base = comfy(opts.get("url", "http://127.0.0.1:8188"))
        self.checkpoint = opts.get("checkpoint", "")
        self.db = ctx.store.db
        with self.db.transaction():
            self.db.execute(
                "CREATE TABLE IF NOT EXISTS imagine_jobs(scope TEXT,base TEXT,id TEXT,PRIMARY KEY(scope,base,id))"
            )

    @tool(
        "Queue an image only on explicit request. Use a standard SD checkpoint from the configured ComfyUI.",
        risk=Risk.WRITE,
        core=True,
    )
    def imagine(self, prompt: str, checkpoint: str = "") -> str:
        if not 0 < len(prompt.strip()) <= 3000:
            raise ValueError("prompt")
        items = get_json(self.base + "/object_info/CheckpointLoaderSimple", timeout=10)
        names = items["CheckpointLoaderSimple"]["input"]["required"]["ckpt_name"][0]
        if not names:
            raise ValueError("No checkpoint")
        model = checkpoint or self.checkpoint or names[0]
        if model not in names:
            raise ValueError("Unknown checkpoint")
        payload = workflow(prompt, model, secrets.randbits(48))
        result = post_json(self.base + "/prompt", {"prompt": payload}, timeout=25)
        job = result["prompt_id"]
        if not re.fullmatch("[a-zA-Z0-9_-]{1,128}", job):
            raise ValueError("invalid id")
        with self.db.transaction():
            self.db.execute(
                "INSERT OR IGNORE INTO imagine_jobs VALUES(?,?,?)",
                (current_scope(), self.base, job),
            )
        return job

    @tool(
        "Check a queued image and list produced filenames on the configured server.",
        core=True,
    )
    def imagine_status(self, job: str) -> str:
        if not self.db.execute(
            "SELECT 1 FROM imagine_jobs WHERE scope=? AND base=? AND id=?",
            (current_scope(), self.base, job),
        ).fetchone():
            raise ValueError("Unknown job")
        data = get_json(self.base + "/history/" + job, timeout=15).get(job)
        if not data:
            return "pending"
        return json.dumps(
            {
                "status": data.get("status", {}).get("status_str", "unknown"),
                "files": [
                    x["filename"]
                    for out in data["outputs"].values()
                    for x in out.get("images", [])
                ],
            },
            ensure_ascii=False,
        )
