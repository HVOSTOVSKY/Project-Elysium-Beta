# Public tree and dependency boundaries

The source census in [inventory.json](inventory.json) counts each tracked file once per matching indicator. These are triage signals, including tests, literals and documentation. They do not establish that a credential is real. The report contains aggregates and module edges only. The scan reads committed blobs, skips links, dependency mirrors and working data, parses Python import declarations and compares them to plugin manifests. Runtime lookups and external executables need separate checks.

The earlier preview used the isolated Python core, SQLite store, event bus, registry, queue, module packager, offline studio engines and verified sample manifests from the previous public port. The current [migration plan](full-port.md) and [comparison report](parity.json) track the expanded edition. The personal daemon, home directory, conversation history, game saves, command channel, private desktop controls, management scripts and model files have no place in a public install.

| Capability | Required for activation | Optional or degraded mode |
|---|---|---|
| Core, diary, GM, local web | Python 3.11+ and SQLite | A model endpoint for conversation. The rules engine can resolve actions offline. |
| Linux workstation | Rust/Slint, ALSA, libmpv, EGL, fontconfig, local_web | Optional model and sample libraries. See [setup](../setup.md#linux-workstation). |
| Desktop | Slint binary, built using Rust and Cargo when needed | Local web runs independently |
| Euterpe | NumPy for analysis | Native engine for rendering, audio device for monitoring, Faust for DSP compilation, VCSL for samples |
| Irida | Core for editable documents | Native renderer for previews and exports |
| Imagine | Reachable ComfyUI service | Local or remote by explicit selection |
| Movie export | FFmpeg and ffprobe | Generation and upscaling use separate model runtimes |
| Avatar preparation | Blender | Plain chat without avatar |
| GameSmith | Steam plus Proton or Wine outside Windows | Read-only Steam cards and details. Separate trusted GameSmith CLI for additional operations via desktop control |
| Speech | Whisper runtime and model for recognition, local voice engine for synthesis | Russian profile may use GigaAM |
| Messaging | Explicit channel credentials and allowed accounts | Standalone desktop and local web do not need a messenger |

The [module graph](../../distribution/modules.toml) distinguishes required modules, activation checks and recommendations. This is a dependency plan. A catalog entry alone does not mean a module has passed runtime verification.
