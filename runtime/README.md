# Runtime Adapter Contract

The control plane treats each inference backend as a managed local process.

## Backend Definition

Each backend should expose:

- `id`: stable backend id, such as `llamacpp-metal` or `vllm-cuda`
- `kind`: `llamacpp` or `vllm`
- `binary`: executable path
- `version`: runtime build version
- `features`: compile-time features such as CUDA, Metal, AVX512, FlashAttention
- `default_args`: backend-specific launch arguments

## Process Lifecycle

The control plane owns:

- start
- stop
- restart
- health check
- log tail
- status and metrics normalization

Backends should not be exposed directly to third-party applications. External
applications call the gateway API, and the gateway routes to the selected local
backend.

## API Surface

The product-facing API should remain stable even when backend binaries change:

- OpenAI-compatible `/v1/models`
- OpenAI-compatible `/v1/chat/completions`
- Future Anthropic-compatible `/v1/messages`
