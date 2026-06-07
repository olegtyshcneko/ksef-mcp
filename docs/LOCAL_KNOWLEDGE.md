# Local Knowledge And LLM Setup

Checked on 2026-06-07. This guide is for optional source-document search and local extraction.
Core KSeF draft validation, FA(3) XML generation, readiness, prepare, and submit must work with
`KNOWLEDGE_MODE=off`.

## Safety Boundary

Local knowledge features are advisory:

- `ksef_add_source_document` stores user-provided source text as untrusted evidence.
- `ksef_search_source_documents` returns snippets for review; snippets do not confirm draft fields.
- `ksef_extract_invoice_source` may propose invoice fields, but it is read-only.
- `ksef_attach_field_provenance` marks suggested fields unconfirmed until the user explicitly
  confirms them.
- Never use local LLM output as the legal basis for VAT, exchange rate, counterparty identity, or
  invoice totals without source evidence and user/accountant confirmation.

## Profiles

### 16 GB RAM Laptop

Start with:

```env
KNOWLEDGE_MODE=fts
LOCAL_LLM_BASE_URL=
LOCAL_LLM_MODEL=
```

This uses SQLite FTS only. It is the default recommendation for first personal use because it has no
model download, no GPU requirement, and keeps the first invoice workflow deterministic.

If local vector search is needed, use `hybrid` only after a local OpenAI-compatible embeddings
endpoint is running. For Ollama, pull `bge-m3` first and use the Ollama model name:

```env
KNOWLEDGE_MODE=hybrid
LOCAL_LLM_BASE_URL=http://localhost:11434/v1
EMBEDDING_MODEL=bge-m3
```

`BAAI/bge-m3` is the upstream/Hugging Face style model id used by the code default and by some
OpenAI-compatible runtimes. Ollama exposes the same family as `bge-m3`. Both refer to a multilingual
embedding model that works well for Polish/English source material, but it is not mandatory. If it
is too heavy on the machine, stay on `fts` or use a smaller embedding model exposed by the same
local endpoint, for example `qwen3-embedding:0.6b`.

For optional extraction/advice on 16 GB, use a 4B class quantized instruction model first. Keep
prompts short and treat every output as advisory:

```env
LOCAL_LLM_BASE_URL=http://localhost:11434/v1
LOCAL_LLM_MODEL=qwen3:4b
```

Model names are backend-specific. Verify the local model name with the chosen server before setting
`LOCAL_LLM_MODEL`.

### 32 GB RAM Laptop

For a stronger local extractor/advisor, use a 7B-9B class quantized instruction model:

```env
KNOWLEDGE_MODE=hybrid
LOCAL_LLM_BASE_URL=http://localhost:11434/v1
LOCAL_LLM_MODEL=qwen3:8b
EMBEDDING_MODEL=bge-m3
```

This profile is still advisory and should not be used to bypass the draft confirmation gates.
Avoid 20B+ local models for this project unless the machine has enough GPU/CPU memory and you have
measured latency on your own documents.

## Local Endpoint Options

Ollama exposes OpenAI-compatible `/v1/chat/completions`, `/v1/responses`, and `/v1/embeddings`
endpoints on `http://localhost:11434/v1`. Pull a model first, then set
`LOCAL_LLM_BASE_URL=http://localhost:11434/v1` and `LOCAL_LLM_MODEL` to the pulled model name.
For embeddings on Ollama, set `EMBEDDING_MODEL` to a pulled embedding model such as `bge-m3`,
`qwen3-embedding:0.6b`, `qwen3-embedding:4b`, or `qwen3-embedding:8b`.

llama.cpp `llama-server` also exposes OpenAI-compatible chat and embeddings endpoints, commonly on
`http://localhost:8080/v1`. Use it when you want direct GGUF control, explicit quantization, or a
non-Ollama runtime.

## Smoke Checklist

1. Keep `KSEF_ENV=test` and `KSEF_ALLOW_PROD=false`.
2. Run with `KNOWLEDGE_MODE=fts` first and confirm normal draft tools still work.
3. Add a source document with `ksef_add_source_document`.
4. Search it with `ksef_search_source_documents(search_mode="fts")`.
5. Only after that, enable `hybrid` and repeat source ingest/search with an embedding endpoint.
6. If `LOCAL_LLM_MODEL` is configured, call `ksef_extract_invoice_source` on a small source and
   verify suggested fields remain unconfirmed.
7. Run `ksef_validate_invoice_draft`; prepare must stay blocked until advisory fields are
   explicitly confirmed.

## Sources

- Ollama OpenAI compatibility docs: `https://docs.ollama.com/api/openai-compatibility`
- Ollama model library: `https://ollama.com/library`
- BAAI bge-m3 model card: `https://huggingface.co/BAAI/bge-m3`
- llama.cpp server README: `https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md`
