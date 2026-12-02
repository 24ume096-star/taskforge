"""TaskForge — an automated Coding Task Factory for Harbor.

TaskForge reads a real repository pinned at a release commit and produces
feature-development task packages (instruction, reference solution, hidden
fail-to-pass tests, pass-to-pass regression list, Docker environment) that
follow the Harbor task interface, then proves each package valid with a
validation gauntlet (nop/oracle runs, flake reruns, mutation testing, static
lints) before it is published.
"""

__version__ = "1.0.0"
