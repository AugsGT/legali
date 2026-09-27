"""
Merges the adapter into the base model, converts it to GGUF with llama.cpp
and registers it in Ollama. Get llama.cpp first (see training/README.md).

Run from the project root (Ollama must be running):
    python training/export_to_ollama.py
Then set LLM_MODEL=legali in .env
"""

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

import torch
from peft import PeftModel
from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig

TRAINING_DIR = Path(__file__).resolve().parent
BASE_MODEL = "Qwen/Qwen2.5-1.5B-Instruct"

CONVERTER = TRAINING_DIR / "tools" / "llama.cpp" / "convert_hf_to_gguf.py"

# Qwen chat format. num_ctx must fit the retrieved sections.
MODELFILE = '''FROM ./model.gguf
TEMPLATE """{{- range .Messages }}<|im_start|>{{ .Role }}
{{ .Content }}<|im_end|>
{{ end }}<|im_start|>assistant
"""
PARAMETER stop "<|im_end|>"
PARAMETER stop "<|im_start|>"
PARAMETER temperature 0
PARAMETER num_ctx 8192
'''


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default=BASE_MODEL)
    parser.add_argument("--adapter", default=str(TRAINING_DIR / "outputs" / "adapter"))
    parser.add_argument("--name", default="legali")
    # q8_0 is about 1.6 GB, f16 about 3.1 GB. Both fit in 6 GB of GPU memory
    parser.add_argument("--outtype", default="q8_0", choices=["q8_0", "f16"])
    parser.add_argument("--keep-files", action="store_true")
    args = parser.parse_args()

    if not Path(args.adapter, "adapter_config.json").exists():
        raise SystemExit(f"No adapter found in {args.adapter}. Train the model first.")

    if not CONVERTER.exists():
        raise SystemExit(f"Converter not found: {CONVERTER}. See training/README.md.")

    merged_dir = TRAINING_DIR / "outputs" / "merged"
    gguf_dir = TRAINING_DIR / "outputs" / "gguf"
    gguf_dir.mkdir(parents=True, exist_ok=True)

    # The adapter learned on top of 4-bit weights, so it must be merged into
    # those same weights. Merging into the full precision model changes answers.
    print("Merging adapter into the base model...")
    model = AutoModelForCausalLM.from_pretrained(
        args.model,
        quantization_config=BitsAndBytesConfig(
            load_in_4bit=True,
            bnb_4bit_quant_type="nf4",
            bnb_4bit_compute_dtype=torch.bfloat16,
        ),
        device_map={"": 0},
    )
    model = model.dequantize()
    model = PeftModel.from_pretrained(model, args.adapter)
    model = model.merge_and_unload()
    model.save_pretrained(merged_dir)
    AutoTokenizer.from_pretrained(args.model).save_pretrained(merged_dir)

    print("Converting to GGUF...")
    subprocess.run(
        [
            sys.executable,
            str(CONVERTER),
            str(merged_dir),
            "--outfile",
            str(gguf_dir / "model.gguf"),
            "--outtype",
            args.outtype,
        ],
        check=True,
    )
    (gguf_dir / "Modelfile").write_text(MODELFILE, encoding="utf-8")

    print(f"Creating Ollama model '{args.name}'...")
    subprocess.run(
        ["ollama", "create", args.name, "-f", "Modelfile"],
        cwd=gguf_dir,
        check=True,
    )

    # Ollama keeps its own copy, so these large folders are not needed
    if not args.keep_files:
        shutil.rmtree(merged_dir)
        shutil.rmtree(gguf_dir)

    print(f"Done. Test it with: ollama run {args.name}")


if __name__ == "__main__":
    main()
