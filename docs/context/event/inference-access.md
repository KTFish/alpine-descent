# Inference access & credits (sprintd perks, after check-in)

*Verbatim snapshot of the event page, copied 4 Dec 2026 (as of `d44ec57`). Not maintained; the source link below is authoritative.*

Source: sprintd event page (pasted by the team)

---

## Inference support — CSCS via Keera Gateway (personal code, after check-in)

CSCS provides inference for the v1.5 Apertus models. Access runs through the Keera gateway.

**Endpoint (OpenAI-compatible base URL):** `https://gateway.keera.ch/api/v1`

| Model id | Notes |
| --- | --- |
| `apertus-v1-5-8b` | Supports tool calls |
| `apertus-v1-5-8b-thinking` | Reasoning mode, no tool calls |
| `apertus-v1-5-70b` | Supports tool calls |
| `apertus-v1-5-70b-thinking` | Reasoning mode, no tool calls |

**How to redeem:** all codes have been claimed. Each team gets its own key. Ask Sabine Wildemann on site or on Discord, giving your team name and your own name. Discord: https://discord.com/invite/hack-apertus

Template repo env vars:

```
LLM_NAME=apertus-v1-5-70b
LLM_BASE_URL=https://gateway.keera.ch/api/v1
LLM_API_KEY=<team key — keep in .env, never commit>
```

## $10 credits — Hugging Face (after check-in)

- $10 in credits for Inference Providers, Inference Endpoints, Jobs, Spaces, compute, storage and more (subscription fees excluded)
- One redemption per user; credits expire 1 year after redeeming
- Personal HF account needed
- Claim: https://huggingface.co/coupons/claim/HFxHackApertus-Basel
