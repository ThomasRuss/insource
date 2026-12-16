# Insource

Outsourcing in reverse. A Claude Code plugin where Claude (Opus) plans the work, writes a spec and acceptance tests for each task, and reviews the result, while a model running on **your own GPU** writes the code. A task only counts as done when Opus's tests pass, run by Insource itself; the local model's own "done" never counts.

## How it works
1. `/insource plan <goal>`: Opus studies your repo, splits the goal into milestones and tasks, and waits for your approval.
2. `/insource run`: for each task, Opus writes the spec and tests, the local model implements it in an isolated, headless Claude Code session, and Insource runs the tests. A pass gets reviewed and committed; a fail goes back to the local model with Opus's diagnosis, or Opus fixes it.
3. Everything lands on an `insource/<run-name>` branch with a report. Nothing is pushed or merged for you.

The local model never sees your Claude login: it gets a dummy token and its own config folder.

## Requirements
- Windows 11, git, Python 3.11 or newer, Claude Code.
- A local inference engine of your choice, installed separately, with a coding model, serving the Anthropic Messages API (`/v1/messages`). Insource does not include one.

## Install

### With AI
Paste this into Claude Code:

> Install the Claude Code plugin from https://github.com/ThomasRuss/insource by following the manual steps in its README. Ask me which local model server I use and how I start it, write the config file, then run its qualify check with `python "<plugin folder>/scripts/insource.py" qualify` in the background and show me the verdict.

### Manually
1. Install the plugin:
   ```powershell
   claude plugin marketplace add ThomasRuss/insource
   claude plugin install insource@insource
   ```
2. Create `%USERPROFILE%\.claude\insource\insource.toml` for your server. Leave out `start` if you start the server yourself:
   ```toml
   [backend]
   url = "http://127.0.0.1:8080"
   start = 'C:\path\to\start-your-server.bat'   # Insource starts it when needed, and stops it after a run

   [worker]
   model = "your-model-name"                     # required: the model name your server uses
   ```
   All settings and their defaults: `config/insource.default.toml` in the plugin folder.
3. Restart Claude Code and run `/insource qualify`. It gives your local model five coding tasks with hidden tests and tells you whether it is good enough to be the worker.

## Commands
| Command | What it does |
|---|---|
| `/insource plan <goal>` | Plan the work and stop for your approval. |
| `/insource run [--unattended]` | Work through the plan; also resumes after a stop. `--unattended` never asks you anything. |
| `/insource <goal>` | Plan and run in one go. |
| `/insource status` | Progress and the last attempts. |
| `/insource qualify` | Check whether your local model can do the job. |
| `/insource backend stop` | Stop the local server and free the GPU. |

## License
MIT
