# New open System One ("Jev-like") models, checked 2026-12-13

Source: hellogumbo/awesome-jev (data/projects.json, 1834 entries, was 28 trading projects at the 2026-09-23 snapshot), its 16 linked lists (all moved 7 to 6800 commits since the pinned SHAs), Hugging Face API, OpenRouter /api/v1/models, Cloudflare Workers AI docs.

Already in the arena or the weekly benchmark: laya, kev, gliner25, jevk5, gliformer, playjev, semif, nanojev, jevlike, simple_jev, anyjev, mini_jev, nico_open_jev, minojev, zefan_open_jev, dasein_open_jev, kairos.

## Hosted APIs (not open weights)
- Cloudflare Workers AI `@cf/cloudflare/clef` (27B multimodal decision model; `clef-flash` 9B per schainks/system_one_client): $0.24 per M input tokens, no output charge, 64k context. Free tier: 10k neurons a day, account-wide (rule: stay under 70%). One round is about 0.6M input tokens.
- OpenRouter `typesafe/jev-router`, `~typesafe/jev-latest` (Jev 1.14), decisions endpoint `/api/alpha/decisions`: price follows the routed model, not free.
- OpenAI and Gemini "Decisions API" are mentioned in the client libraries.

## Open weights, general text, fits an RX 580 8 GB (4B Q4 about 3 GB, 9B Q4 about 5.5 GB)
- sky7350/Mica-v0.5-4B (Apache-2.0, Qwen3.5-4B, GGUF Q8 and IQ4_XS, 3.4k downloads, repo akivet/Mica).
- Mapika/decider-4b (Apache-2.0, Qwen3.5-4B-Base, 3k downloads).
- chaoliangUNSW/Jev-Style-0.8B-Decision-v3-GGUF (Apache-2.0, 0.8B, Q4_K_M, 4.4k downloads; repo lawrence3699/jev-style with MLX and a local server).
- shenjunhao/OpenJev-4B (MIT, Qwen3.5-4B; repo ejhshen/OpenJev, a full reproduction).
- Jwuthrich/selfjev-4b (Qwen3.5-4B, license not stated; repo jwuthri-cloud/SelfJev, vision variants).
- shgao/rsi-jev-v1.0 0.8B, v3.0 2B (Apache-2.0, repo Shanghua-Gao/RSI-Jev, 152 stars, last push 2026-12-11).
- eschatialabs (mertkayacs) Deem-4B, Karar-4B and Deem-4B-GGUF (Apache-2.0, English, Turkish, German).
- vllm-sr/Decision-1.0-Lux-9B (repo carve-jev, license NOASSERTION), autotrust Decider-Mini 9B and Decider-Pro 27B (too big for the GPU at 27B).
- Encoder-sized: samratduttaofficial/WaterSheep (0.2B ModernBERT, Apache-2.0), besktech/ru-jev (0.3B, MIT, Russian).

## Domain models (skip for trading)
cisco-ai/lev-3b (logs), medical-jev-4b, Cyber-JEV, DriveJev, Optio-Audio-Jev, ClinicalJev.

## Caution
typesafe-inc/JEV-27B-Desktop and Jev27B/JEV-27B-Desktop read like keyword-stuffed SEO pages ("jev ai model, jev huggingface, ollama gguf"), not releases. Do not download or run them.

## Next
Pin each chosen model by Hugging Face revision and file SHA-256 (as adapters/semif.md does), check that the model answers the Up and Down options with probabilities, add an adapter and an entry in arena/models.json. Order by fit: Mica-v0.5-4B, decider-4b, Jev-Style-0.8B, OpenJev-4B, selfjev-4b, rsi-jev 2B.
