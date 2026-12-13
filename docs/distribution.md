# 6M.1–6M.3: Windows x64 portable distribution candidate

Development remains scripts/desktop_dev.py with the existing environment and
databases. Release executable resolves runtime next to itself and writes new
settings, inventory/state/desktop databases, artwork and reports under
%LOCALAPPDATA%\Etterna-Tracker\data. No automatic migration or deletion of
development data. First-use detection remains the existing Settings flow.

The manual/branch portable-candidate workflow builds the existing native SSR
and ordinary Dan engines, builds the Tauri release without an installer,
stages official CPython 3.13.13 embeddable x64 (fixed published SHA256),
Node 22.22.2 x64 (compared to upstream SHASUMS256), and Pillow 12.2.0 wheel
selected by a Python 3.13 x64 build interpreter. No runtime pip/npm/Git/Rust.
The build records archive/wheel hashes, upstream commit, engine hashes and
generated dependency lockfiles. The repository does not yet commit all
Cargo/npm lockfiles, so builds are not yet byte-for-byte reproducible.

Reference source files are exported with git show from
ed96e5341fa5d73d13dbccbb2556c1aedee14a68, including MIT license. Runtime
Python and Node validate hashes and restrict source paths to that extracted
reference. Development retains Git reads. The release startup verifies the
runtime manifest. These are integrity checks, not signatures or independent
authentication of a modified package. Artifact signing, full third-party
notice review, security version review and supply-chain pinning are release
gates. No private profile, caches, Reform archive or copyrighted beatmaps
are redistributed. Optional theoretical engine can be staged with --theory
from the existing separately validated build; the default CI candidate stages
it as well, but it is not automatically enabled. A configured trusted reference
or theoretical dependency must not be silently dropped. Existing development
baseline remains unchanged; migration is a later explicit step.

Smoke test uses bundled Python/Node/engines with a Windows-system-only PATH,
runs reference parity/self-tests, exercises native engine protocol, bootstraps
an isolated temporary runtime and checks Python multiprocessing spawn. It
also invokes the release executable in --runtime-check mode, without opening
the GUI. It does not establish GUI/WebView2 functionality on a truly clean Windows PC
or real-profile parity. Those, data migration, installer, updates and public
release remain later stages. Artifact is an unsigned internal candidate.

Launch by extracting the entire artifact into a directory and opening
Etterna-Tracker.exe; keep the runtime directory adjacent. Do not point the
production settings at old development databases. A new runtime may require
recomputation because Python, Node and native binary identities change.
