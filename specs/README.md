# Wikify specs

Each folder is one release. When two specs disagree, the newer one wins, and the code
wins over both.

| Folder | Covers |
|---|---|
| [`product/`](product/README.md) | The first release: architecture, DocTypes, pipeline, jobs and wiki generation. |
| [`0.2/`](0.2/01-project-hierarchy.md) | Projects and the context prompt that steers the AI steps. |
| [`0.5/`](0.5/01-graph-view.md) | The graph view and the references between sections. |
| [`0.6/`](0.6/01-wiki-context-and-lint.md) | The Markdown lint. |
| [`0.7/`](0.7/README.md) | Review queue: how Wikify finds the spots that did not convert cleanly, and their fixes. |
| [`0.8/`](0.8/README.md) | Wiki first: a parse ends in a draft wiki, and the review happens on it. |
| [`0.9/`](0.9/README.md) | Review workspace: the wiki and the PDF side by side, and the activity timeline. |
| [`1.0/`](1.0/README.md) | Home, categories and the Overview tab. |

When a change alters behavior that a spec here describes, update the spec in the same
change.

## Archive

These are no longer in the tree. The tag `archive/pocs-and-old-specs` keeps them, and you
can [browse them on GitHub](https://github.com/bwhtech/wikify/tree/ee1e3367154a4f4488142d4baebb9bf7ae740fd2):

- `scratch/pdf_lab/`, the proof of concept that `wikify/engine/` was ported from. The
  product specs still refer to it by this path.
- `pocs/gpt_parse_load/` and `specs/gpt-poc/`, a second proof of concept.
- `reports/`, the benchmark results of the proof of concept.
- `scripts/spec-loop.sh` and `scripts/prompt.md`, the loop that had Claude build a plan slice by slice.
- `specs/poc-*.md`, the specs of the first proof of concept.
- `specs/0.3/`, `specs/0.4/`, and the parts of `specs/0.2/`, `specs/0.5/` and `specs/0.6/` that are
  not listed above. They hold delivery plans, features that are gone, and behavior that the specs
  above or [`docs/what-is-wikify.md`](../docs/what-is-wikify.md) describe now.

To read one file, run `git show archive/pocs-and-old-specs:<path>`.
