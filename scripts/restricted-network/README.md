# Running TaskForge where container registries are blocked

**You do not need this on a normal machine.** These scripts document how the
evidence in `evidence/` was produced inside a build sandbox that could reach
`archive.ubuntu.com`, PyPI and GitHub, but no container registry, and that
routed HTTPS through a host-only proxy.

1. `make-ubuntu-image.sh` builds an `ubuntu:24.04` image with `debootstrap`
   from the official Ubuntu archive and imports it under the standard tag, so
   the tasks' `FROM ubuntu:24.04` resolves locally. If the sandbox
   re-encrypts TLS with its own CA, pass the CA files as arguments.
2. `tcp_forward.py` exposes a host-only proxy on the Docker bridge so
   containers and BuildKit `RUN` steps can use it (configured through
   `~/.docker/config.json` `proxies`).
3. `start-docker.sh` starts `dockerd` and the forwarder.

The task packages are unchanged by this setup: they still say
`FROM ubuntu:24.04`, and `taskforge harbor-check` reruns them against the real
image anywhere.
