# Winners Media — Claude Plugins

Private marketplace of Claude Code / Cowork plugins used internally at Winners Media.

## Plugins

| Plugin | Description |
| --- | --- |
| `logo-extractor` | Extract website logos and produce web-optimised 250×250 PNGs. Bundles an autonomous skill (Claude does the work) and a Flask web app (for non-technical users). |

## Installation

In Claude Code or Cowork:

```
/plugin marketplace add winnersmedia/claude-plugins
/plugin install logo-extractor@winnersmedia-plugins
```

(Replace `winnersmedia/claude-plugins` with the actual `owner/repo` once pushed.)

For private repos, make sure `gh auth login` has been run, or set `GITHUB_TOKEN` for background auto-updates.

## Updating

Push changes to this repo. Users get them with:

```
/plugin marketplace update winnersmedia-plugins
```
