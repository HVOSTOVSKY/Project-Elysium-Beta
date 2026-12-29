# llama-server options

Check the installed build with `llama-server --help`. Change one parameter at a time.

| Option | Purpose |
|---|---|
| `--model PATH` | GGUF weights |
| `--alias NAME` | Public model alias |
| `--ctx-size N` / `-c` | Context length in tokens |
| `--n-gpu-layers N` / `-ngl` | Layers on GPU |
| `--n-cpu-moe N` | Keep first N MoE layers’ experts on CPU |
| `--cpu-moe` | Keep all experts on CPU |
| `--override-tensor RX=CPU` / `-ot` | Select tensors by name for CPU placement |
| `--threads N` / `-t` | CPU generation threads |
| `--threads-batch N` / `-tb` | Prompt processing threads |
| `--batch-size N` / `-b`, `--ubatch-size N` / `-ub` | Logical and physical prompt batch sizes |
| `--flash-attn on\|off\|auto` / `-fa` | Flash Attention mode |
| `--cache-type-k T` / `-ctk`, `--cache-type-v T` / `-ctv` | KV cache types including f16, q8_0 and q4_0 |
| `--jinja` | Use Jinja chat template |
| `--chat-template-file PATH` | Custom template |
| `--mmproj PATH` | Vision projector |
| `--parallel N` / `-np` | Parallel slots |
| `--metrics` | Enable metrics endpoint |
| `--mlock` | Keep model resident in RAM |
| `--no-mmap` | Read weights without memory mapping |

## Estimate the memory budget

Start from the sizes of the actual weight files. For a rough Q4_K_M planning example, 30 billion parameters at 0.6 bytes each take about 18 GB of weights across CPU and GPU. Allow additional space for scratch buffers, the projector, concurrent requests and the display. Check the server’s placement report after loading.

For conventional attention with equal key and value dimensions, estimate cache bytes as
`2 × layers × KV heads × head dimension × bytes per element × cached tokens`.
For 32 layers, 8 KV heads, dimension 128 and two-byte elements, one token costs 128 KiB and 8192 tokens cost 1 GiB. Quantized caches, hybrid models and shared slots can differ. Read the actual allocation from `KV self size` or the build’s equivalent and compare free memory before and after a long request.

## Read a timing log

- Compare `prompt eval time` and the processed token count for two turns that share a long prefix. Repeated full processing warrants checking the prefix, template and cache reuse.
- Use `eval time` for output generation. Compare tokens per second with identical sampling, context and output length.
- After a GPU allocation failure, reduce context or offload fewer layers. For supported MoE models, try moving more expert layers to the CPU. Measure the latency tradeoff.
- If the log says `failed to mlock`, check the process memory-lock limit and available RAM before enabling memory locking. Keep a working baseline to roll back to.
