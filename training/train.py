"""
QLoRA fine-tuning, sized for a 6 GB GPU.

Run from the project root:
    python training/train.py --max-steps 5     (quick test)
    python training/train.py                   (full training)
    python training/train.py --resume          (continue after stopping)
"""

import argparse
import json
from pathlib import Path

import torch
from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training
from transformers import (
    AutoModelForCausalLM,
    AutoTokenizer,
    BitsAndBytesConfig,
    Trainer,
    TrainingArguments,
)

TRAINING_DIR = Path(__file__).resolve().parent
DATA_DIR = TRAINING_DIR / "data"
BASE_MODEL = "Qwen/Qwen2.5-1.5B-Instruct"


def load_examples(path, tokenizer, max_length):
    """Turns chat messages into token ids. Only the answer is learned (labels)."""
    examples = []
    skipped = 0

    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            messages = json.loads(line)["messages"]
            prompt = tokenizer.apply_chat_template(
                messages[:-1], tokenize=False, add_generation_prompt=True
            )
            full = tokenizer.apply_chat_template(messages, tokenize=False)

            prompt_ids = tokenizer(prompt, add_special_tokens=False)["input_ids"]
            input_ids = tokenizer(full, add_special_tokens=False)["input_ids"]

            # Cutting an answer would teach the model to stop early, so skip
            if len(input_ids) > max_length:
                skipped += 1
                continue

            labels = [-100] * len(prompt_ids) + input_ids[len(prompt_ids) :]
            examples.append({"input_ids": input_ids, "labels": labels})

    print(f"{path.name}: {len(examples)} examples, {skipped} too long and skipped")
    return examples


class PadCollator:
    """Pads every example in a batch to the same length."""

    def __init__(self, pad_id):
        self.pad_id = pad_id

    def __call__(self, batch):
        length = max(len(item["input_ids"]) for item in batch)
        input_ids, attention_mask, labels = [], [], []

        for item in batch:
            size = len(item["input_ids"])
            padding = length - size
            input_ids.append(item["input_ids"] + [self.pad_id] * padding)
            attention_mask.append([1] * size + [0] * padding)
            labels.append(item["labels"] + [-100] * padding)

        return {
            "input_ids": torch.tensor(input_ids),
            "attention_mask": torch.tensor(attention_mask),
            "labels": torch.tensor(labels),
        }


def load_model(name):
    quantization = BitsAndBytesConfig(
        load_in_4bit=True,
        bnb_4bit_quant_type="nf4",
        bnb_4bit_compute_dtype=torch.bfloat16,
        bnb_4bit_use_double_quant=True,
    )
    model = AutoModelForCausalLM.from_pretrained(
        name,
        quantization_config=quantization,
        device_map={"": 0},
        dtype=torch.bfloat16,
    )
    model.config.use_cache = False
    model = prepare_model_for_kbit_training(
        model, gradient_checkpointing_kwargs={"use_reentrant": False}
    )

    lora = LoraConfig(
        r=16,
        lora_alpha=32,
        lora_dropout=0.05,
        bias="none",
        task_type="CAUSAL_LM",
        target_modules=[
            "q_proj",
            "k_proj",
            "v_proj",
            "o_proj",
            "gate_proj",
            "up_proj",
            "down_proj",
        ],
    )
    model = get_peft_model(model, lora)
    model.print_trainable_parameters()
    return model


class LowMemoryTrainer(Trainer):
    """
    The default loss scores every token against the 150k word vocabulary,
    which does not fit in 6 GB. Only the answer tokens are needed, so the
    model computes outputs for the end of each example only.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Our loss is a per batch mean, so Trainer must divide by grad_accum
        self.loss_is_scaled_for_ga = False

    def compute_loss(
        self, model, inputs, return_outputs=False, num_items_in_batch=None
    ):
        inputs = dict(inputs)
        labels = inputs.pop("labels")

        # Position of the first answer token in the batch
        first = (labels != -100).int().argmax(dim=1).min().item()
        keep = labels.shape[1] - first + 1

        outputs = model(**inputs, logits_to_keep=keep)

        # The output at one position predicts the next token
        logits = outputs.logits[:, :-1].float()
        targets = labels[:, -keep:][:, 1:]
        loss = torch.nn.functional.cross_entropy(
            logits.reshape(-1, logits.shape[-1]),
            targets.reshape(-1),
            ignore_index=-100,
        )
        return (loss, outputs) if return_outputs else loss


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default=BASE_MODEL)
    parser.add_argument("--output", default=str(TRAINING_DIR / "outputs" / "adapter"))
    parser.add_argument("--epochs", type=float, default=3)
    parser.add_argument("--batch-size", type=int, default=1)
    parser.add_argument("--grad-accum", type=int, default=16)
    parser.add_argument("--learning-rate", type=float, default=2e-4)
    parser.add_argument("--max-length", type=int, default=1792)
    parser.add_argument("--max-steps", type=int, default=-1)
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()

    if not torch.cuda.is_available():
        raise SystemExit("No CUDA GPU found. Install the CUDA build of PyTorch.")
    if not (DATA_DIR / "train.jsonl").exists():
        raise SystemExit("Run 'python training/prepare_data.py' first.")

    tokenizer = AutoTokenizer.from_pretrained(args.model)
    if tokenizer.pad_token_id is None:
        tokenizer.pad_token = tokenizer.eos_token

    train_data = load_examples(DATA_DIR / "train.jsonl", tokenizer, args.max_length)
    val_data = load_examples(DATA_DIR / "val.jsonl", tokenizer, args.max_length)

    smoke_test = args.max_steps > 0
    if smoke_test:
        val_data = val_data[:8]

    model = load_model(args.model)

    training_args = TrainingArguments(
        output_dir=args.output,
        num_train_epochs=args.epochs,
        max_steps=args.max_steps,
        per_device_train_batch_size=args.batch_size,
        per_device_eval_batch_size=1,
        gradient_accumulation_steps=args.grad_accum,
        gradient_checkpointing=True,
        gradient_checkpointing_kwargs={"use_reentrant": False},
        learning_rate=args.learning_rate,
        lr_scheduler_type="cosine",
        warmup_steps=2 if smoke_test else 30,
        optim="adamw_bnb_8bit",
        bf16=True,
        logging_steps=1 if smoke_test else 10,
        eval_strategy="steps",
        eval_steps=args.max_steps if smoke_test else 50,
        prediction_loss_only=True,
        save_strategy="steps",
        save_steps=args.max_steps if smoke_test else 50,
        save_total_limit=2,
        report_to="none",
        dataloader_num_workers=0,
        remove_unused_columns=False,
    )

    trainer = LowMemoryTrainer(
        model=model,
        args=training_args,
        train_dataset=train_data,
        eval_dataset=val_data,
        data_collator=PadCollator(tokenizer.pad_token_id),
    )
    trainer.train(resume_from_checkpoint=args.resume or None)

    trainer.save_model(args.output)
    tokenizer.save_pretrained(args.output)

    peak = torch.cuda.max_memory_allocated() / 1024**3
    print(f"Adapter saved to {args.output}")
    print(f"Peak GPU memory used: {peak:.2f} GB")


if __name__ == "__main__":
    main()
