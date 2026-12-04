"""NVIDIA Nemotron Parse (2.0 or 3.5) on a Modal GPU, for the OCR accuracy benchmark (eval/ocr_bench.py).
Offline experiment only; the app never calls this.

    NP_MODEL=3.5 modal run serving/modal_nemotron_parse.py --pages eval/outputs/ocr-bench/pages --out eval/outputs/ocr-bench/nemotron-parse-3.5.json
    NP_MODEL=2.0 modal run serving/modal_nemotron_parse.py --pages eval/outputs/ocr-bench/pages --out eval/outputs/ocr-bench/nemotron-parse-2.0.json

Same output as serving/modal_paddleocr.py, {page_file: {"lines": [{text, cls, box}], "seconds"}}, so
`python -m eval.ocr_bench score` compares all engines unchanged. Unlike PaddleOCR, Nemotron Parse is generative
(an image -> text decoder): it gives no confidence scores and can write plausible text that is not on the page.
The raw model output per page goes to <out dir>/raw/<engine>/ (outside the scored folder) for that inspection.

The container runs `vllm serve` as the model cards show (OpenAI-compatible chat call, greedy decoding,
repetition_penalty 1.1, special tokens kept for postprocessing). Pages are sent one at a time, so "seconds"
is single-page latency, comparable to PaddleOCR's. Runs as an ephemeral app: the GPU exists only for the
duration of the command.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

import modal

NP_MODEL = os.environ.get("NP_MODEL", "3.5")
MODELS = {  # pinned Hub revisions, checked 2026-11-26
    "2.0": {"repo": "nvidia/NVIDIA-Nemotron-Parse-2.0", "revision": "4e021c03edc92e715d5d788921a927d0cbb4b4d1"},
    "3.5": {"repo": "nvidia/Nemotron-3.5-Parse", "revision": "ea2e1fe486bea3e7d0d505df9bafa4ad562407a0"},
}
if NP_MODEL not in MODELS:
    raise SystemExit(f"NP_MODEL must be one of {', '.join(MODELS)}")
M = MODELS[NP_MODEL]
VLLM_VERSION = "0.26.0"  # 2.0 supports vLLM 0.20-0.26; 3.5 was validated on 0.26.0 (runtime_compatibility.json)
GPU = os.environ.get("NP_GPU", "L4")  # same GPU as the PaddleOCR run; both models are < 1B parameters
MODEL_DIR = "/models/nemotron-parse"
PORT = 8000
# Both cards' default prompt is this, except 2.0 defaults to <predict_no_text_in_pic>. Bills have stamps and
# logos with text in them, and OCR should read everything, so both models get <predict_text_in_pic>.
TASK_PROMPT = "</s><s><predict_bbox><predict_classes><output_markdown><predict_text_in_pic>"
MAX_TOKENS = 8192

image = (
    modal.Image.from_registry("nvidia/cuda:12.8.1-devel-ubuntu22.04", add_python="3.12")
    .entrypoint([])
    .uv_pip_install(f"vllm=={VLLM_VERSION}", "huggingface_hub[cli]", "beautifulsoup4", "openai", "requests")
    # Weights and the repo's Python helpers are baked into the image (no volume): 1.3 GB (3.5) / 3.6 GB (2.0).
    # One --exclude per pattern: extra bare arguments would be read as file names to download.
    .run_commands(f"hf download {M['repo']} --revision {M['revision']} --local-dir {MODEL_DIR} "
                  + " ".join(f"--exclude '{p}'" for p in ("reference/*", "assets/*", "dflash2/*", "model-cards/*",
                                                          "*.pdf", "*.gif", "*.png"))
                  + f" && ls {MODEL_DIR}")
)
if NP_MODEL == "3.5":
    # 3.5 ships a vLLM plugin (entry point vllm.general_plugins) and wants transformers 5.14.x; its validated
    # runtime is vllm 0.26.0 + transformers 5.14.1. --no-deps so the plugin doesn't reinstall torch/vLLM.
    image = image.uv_pip_install("transformers==5.14.1").run_commands(f"pip install --no-deps {MODEL_DIR}")
else:
    # 2.0's checkpoint has no lm_head.weight (tied to the decoder embedding), and vLLM 0.26 leaves its separate
    # output head uninitialised: the model then writes only "<s><s><s>..." (2026-11-26). The card's
    # sitecustomize.py patch is meant to re-tie it at load, but it never ran here (no "[np-vllm-tie-patch]" log
    # line; it swallows import errors at interpreter start). So materialise the tie in the checkpoint instead.
    image = image.run_commands(
        "python -c \"from safetensors.torch import load_file, save_file; "
        f"p='{MODEL_DIR}/model.safetensors'; sd=load_file(p); "
        "k=sorted((k for k in sd if k.endswith('decoder.embed_tokens.weight')), key=len); print('tie', k); "
        "assert k and 'lm_head.weight' not in sd; sd['lm_head.weight']=sd[k[0]].clone(); "
        "save_file(sd, p, metadata={'format': 'pt'})\"")
# Never set PYTHONPATH on the image: Modal's own runtime uses it, and replacing it breaks container startup
# (ModuleNotFoundError: grpclib, 2026-11-26). Extra paths go to the vllm subprocess only (VLLM_PYTHONPATH),
# and to sys.path for the postprocessing import.
# 2.0: the card's tied-embedding patch (sitecustomize.py) is needed on some vLLM builds; harmless otherwise.
VLLM_PYTHONPATH = MODEL_DIR if NP_MODEL == "3.5" else f"{MODEL_DIR}/vllm_tied_patch:{MODEL_DIR}"

engine = f"nemotron-parse-{NP_MODEL}"
app = modal.App(f"{engine.replace('.', '')}-ocr-bench")


def to_lines(raw: str) -> list[dict]:
    """Model output -> one entry per text line, tables as markdown rows (same shape as the other engines)."""
    import sys

    if MODEL_DIR not in sys.path:
        sys.path.insert(0, MODEL_DIR)
    from postprocessing import extract_classes_bboxes, postprocess_text  # from the model repo

    lines = []
    classes, boxes, texts = extract_classes_bboxes(raw)
    for cls, box, text in zip(classes, boxes, texts):
        try:
            text = postprocess_text(text, cls=cls, table_format="markdown", text_format="plain")
        except Exception:  # a malformed table: keep the raw LaTeX, its numbers still count
            pass
        for part in text.splitlines():
            if part.strip():
                lines.append({"text": part, "cls": cls, "box": [round(v, 4) for v in box]})
    if not lines and raw.strip():  # output without block markup: strip the control tokens and keep the text
        import re

        lines = [{"text": t} for t in re.sub(r"<[^>\s]+>", " ", raw).splitlines() if t.strip()]
    return lines


@app.cls(image=image, gpu=GPU, timeout=60 * 60, max_containers=1)
class Parser:
    @modal.enter()
    def start(self) -> None:
        import subprocess

        import requests

        cmd = ["vllm", "serve", MODEL_DIR, "--served-model-name", "nemotron-parse", "--trust-remote-code",
               "--dtype", "bfloat16", "--port", str(PORT), "--max-num-seqs", "8",
               "--limit-mm-per-prompt", '{"image": 1}', "--chat-template", f"{MODEL_DIR}/chat_template.jinja",
               "--uvicorn-log-level", "warning"]
        if os.environ.get("NP_ATTENTION_BACKEND"):
            cmd += ["--attention-backend", os.environ["NP_ATTENTION_BACKEND"]]
        print("Starting:", " ".join(cmd))
        start = time.monotonic()
        env = {**os.environ, "PYTHONPATH": ":".join(p for p in (VLLM_PYTHONPATH, os.environ.get("PYTHONPATH")) if p)}
        self.proc = subprocess.Popen(cmd, env=env)
        while True:
            if self.proc.poll() is not None:
                raise RuntimeError(f"vllm serve exited with code {self.proc.returncode}")
            try:
                if requests.get(f"http://127.0.0.1:{PORT}/health", timeout=2).ok:
                    break
            except requests.RequestException:
                pass
            time.sleep(2)
        print(f"vLLM ready in {time.monotonic() - start:.0f} s")

    @modal.method()
    def run(self, name: str, png: bytes) -> tuple[str, dict]:
        import base64

        from openai import OpenAI

        client = OpenAI(base_url=f"http://127.0.0.1:{PORT}/v1", api_key="EMPTY")
        url = "data:image/png;base64," + base64.b64encode(png).decode()
        start = time.monotonic()
        resp = client.chat.completions.create(
            model="nemotron-parse",
            messages=[{"role": "user", "content": [{"type": "text", "text": TASK_PROMPT},
                                                   {"type": "image_url", "image_url": {"url": url}}]}],
            max_tokens=MAX_TOKENS, temperature=0,
            extra_body={"top_k": 1, "repetition_penalty": 1.1, "skip_special_tokens": False},
        )
        seconds = round(time.monotonic() - start, 3)
        raw = resp.choices[0].message.content or ""
        return name, {"lines": to_lines(raw), "seconds": seconds, "raw": raw,
                      "finish_reason": resp.choices[0].finish_reason,
                      "output_tokens": resp.usage.completion_tokens if resp.usage else None}


    @modal.method()
    def run_multi(self, name: str, png: bytes, mode: str) -> tuple[str, dict]:
        """3.5 only: the repo's DocumentParser in double (full page + re-read of each predicted table crop) or
        triple mode (adds a separate layout-detection pass). Lines come from its merged Markdown."""
        import io
        import re
        import sys

        from PIL import Image

        sys.path.insert(0, MODEL_DIR)
        from nemotron_parse.inference import DocumentParser

        image = Image.open(io.BytesIO(png)).convert("RGB")
        start = time.monotonic()
        with DocumentParser(base_url=f"http://127.0.0.1:{PORT}/v1", model="nemotron-parse") as parser:
            doc = parser.parse(image, mode=mode)
        seconds = round(time.monotonic() - start, 3)
        # HTML tables -> one line per row with cells kept apart, then drop the remaining tags
        text = re.sub(r"</tr>", "\n", re.sub(r"</t[dh]>", " | ", doc["markdown"]))
        text = re.sub(r"<[^>]+>", " ", text)
        lines = [{"text": t.strip()} for t in text.splitlines() if t.strip()]
        stages = doc["stages"]
        raw = "\n\n".join([f"=== fullpage\n{stages['fullpage']['raw_out']}"]
                          + ([f"=== detection\n{stages['detection']['raw_out']}"] if "detection" in stages else [])
                          + [f"=== crop {c['crop_id']} {c['detector_label']} {c['crop_bbox_pixels']}\n{c['raw_out']}"
                             for c in stages["crops"]]
                          + [f"=== merged markdown\n{doc['markdown']}"])
        return name, {"lines": lines, "seconds": seconds, "raw": raw, "finish_reason": "stop",
                      "output_tokens": sum((s.get("usage") or {}).get("completion_tokens", 0)
                                           for s in [stages["fullpage"], stages.get("detection", {}), *stages["crops"]]),
                      "requests": doc["inference"]["requests"]}


@app.local_entrypoint()
def main(pages: str, out: str, limit: int = 0, only: str = "", mode: str = "single") -> None:
    """--only: comma-separated page files. --mode single|double|triple (double/triple need NP_MODEL=3.5)."""
    if mode != "single" and NP_MODEL != "3.5":
        raise SystemExit("double/triple use the 3.5 repo's DocumentParser; set NP_MODEL=3.5")
    files = sorted(Path(pages).glob("*.png"))
    if only:
        files = [f for f in files if f.name in set(only.split(","))]
    files = files[: limit or None]
    if not files:
        raise SystemExit(f"No .png pages in {pages}")
    label = engine if mode == "single" else f"{engine}-{mode}"
    print(f"{label} on {len(files)} pages, GPU {GPU}")
    raw_dir = Path(out).parent / "raw" / label
    raw_dir.mkdir(parents=True, exist_ok=True)
    results, wall = {}, time.monotonic()
    parser = Parser()
    calls = (parser.run.starmap(((f.name, f.read_bytes()) for f in files), order_outputs=False) if mode == "single"
             else parser.run_multi.starmap(((f.name, f.read_bytes(), mode) for f in files), order_outputs=False))
    for name, data in calls:
        (raw_dir / f"{Path(name).stem}.txt").write_text(data.pop("raw"), encoding="utf-8")
        results[name] = data
        flag = "" if data["finish_reason"] == "stop" else f"  (finish_reason={data['finish_reason']}: cut off)"
        print(f"  {name}: {len(data['lines'])} lines, {data['output_tokens']} tokens in {data['seconds']} s{flag}")
    Path(out).write_text(json.dumps(results, ensure_ascii=False))
    print(f"Wrote {out} ({time.monotonic() - wall:.0f} s wall); raw output in {raw_dir}")
