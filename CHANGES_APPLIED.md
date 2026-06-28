# Changes Applied - 2026-06-17

## 1. IndicConformer Model Download Timeout Fix + GPU Optimization
**File:** `back_end/indic_conformer_asr_api.py`

- Added `resume_download=True` to `AutoModel.from_pretrained()` to resume partial downloads
- Sets `HF_HUB_DOWNLOAD_TIMEOUT` to 300s (configurable via `HF_HUB_DOWNLOAD_TIMEOUT` env var)
- **NEW:** Fixed missing `.to(_ic_device)` call to actually move model to GPU
- **NEW:** Added `torch_dtype=torch.float16` on CUDA for faster inference and VRAM savings
- Added import for `huggingface_hub.constants`

```python
from huggingface_hub import constants

hf_timeout = int(os.environ.get("HF_HUB_DOWNLOAD_TIMEOUT", "300"))
constants.HF_HUB_DOWNLOAD_TIMEOUT = hf_timeout

# Use float16 for CUDA to save VRAM and speed up inference
model_kwargs = {
    "trust_remote_code": True,
    "resume_download": True,
    "local_files_only": False,
}
if _ic_device == "cuda":
    model_kwargs["torch_dtype"] = torch.float16

_ic_model = AutoModel.from_pretrained(MODEL_ID, **model_kwargs).to(_ic_device)
```

## 2. SQLAlchemy Connection Pool Settings
**File:** `back_end/app/db.py`

- Added `pool_size=20` - number of persistent connections
- Added `max_overflow=40` - additional connections when pool is exhausted
- Added `pool_timeout=60` - seconds to wait for a connection from the pool
- Increased PostgreSQL connect timeout from 5s to 10s

```python
kwargs = {
    "pool_pre_ping": True,
    "pool_size": 20,
    "max_overflow": 40,
    "pool_timeout": 60,
}
```

## 3. JWT Secret Key Security
**File:** `back_end/app/auth/jwt_utils.py`

- Auto-generates 64-byte secure fallback if `AUTH_JWT_SECRET` is not set
- Warns if existing key is under 32 bytes (minimum for HS256)
- Added `secrets` module import

```python
_raw_secret = os.getenv("AUTH_JWT_SECRET", "")
if not _raw_secret:
    JWT_SECRET = secrets.token_urlsafe(64)
elif len(_raw_secret.encode()) < 32:
    warnings.warn(f"AUTH_JWT_SECRET is only {len(_raw_secret.encode())} bytes...")
    JWT_SECRET = _raw_secret
else:
    JWT_SECRET = _raw_secret
```

## 4. Updated .env.example
**File:** `back_end/.env.example`

- Added `HF_HUB_DOWNLOAD_TIMEOUT=300` with documentation
- Updated `AUTH_JWT_SECRET` to a longer example (64+ bytes)
- Added commented `HF_HUB_ENABLE_HF_TRANSFER=1` for faster downloads
- Added comments explaining Hugging Face settings

## Environment Variables to Set

Copy these to your `.env` file:

```bash
# Generate a new JWT secret:
python -c "import secrets; print(secrets.token_urlsafe(64))"

# Set in .env:
AUTH_JWT_SECRET=<generated-secret>
HF_HUB_DOWNLOAD_TIMEOUT=300
```

## Recommended Actions

1. **Regenerate your JWT secret** - Old tokens will be invalid
2. **Set `HF_HUB_DOWNLOAD_TIMEOUT=300`** in your `.env` for slow connections
3. **Restart the server** to apply all changes
4. **Consider pre-downloading models** manually to avoid timeout issues on first run

## GPU Setup Instructions

To use CUDA/GPU acceleration:

1. **Ensure CUDA Toolkit is installed** (version 11.8+ recommended for torch 2.5+)
   - Download from: https://developer.nvidia.com/cuda-toolkit

2. **Verify PyTorch has CUDA support:**
   ```bash
   python -c "import torch; print(f'CUDA available: {torch.cuda.is_available()}'); print(f'CUDA version: {torch.version.cuda if torch.cuda.is_available() else \"N/A\"}')"
   ```

3. **Install GPU-optimized ONNX runtime (if not already installed):**
   Edit `requirements.txt`, replace:
   ```
   onnxruntime>=1.18.0
   ```
   with:
   ```
   onnxruntime-gpu>=1.18.0
   ```

4. **Run the server** - IndicConformer will automatically use CUDA/float16 if available

5. **Check the logs** - You'll see "IndicConformer ready on cuda (dtype=float16, ...)" on successful GPU initialization
