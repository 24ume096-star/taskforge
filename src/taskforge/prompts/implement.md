# Implement the feature (reference solution)

Implement the task below in the repository. This becomes the reference solution, so it
must satisfy every requirement exactly, keep all existing tests passing, and match the
project's style (type hints, docstrings, changelog entry in $changelog, a short docs
section if the project documents similar features).

## Instruction
$instruction

## Output format
Return only SEARCH/REPLACE edit blocks, one per change:

path/relative/to/repo.py
<<<<<<< SEARCH
exact lines currently in the file (enough context to be unique)
=======
replacement lines
>>>>>>> REPLACE

An empty SEARCH section creates a new file. Do not edit anything under $test_dir/.

## Source files at the base commit
$sources
