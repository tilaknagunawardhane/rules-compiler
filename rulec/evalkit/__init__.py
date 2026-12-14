"""Evaluation harness: measure how well an agent follows rules, with and without rulec.

Data (demo repo, tasks) lives in eval/. This package holds the machinery:
  tasks.py     load tasks.yaml
  workspace.py build a fresh project copy for one run and one condition
  agents.py    FakeAgent (free, scripted) and ClaudeCodeAgent (real, headless)
  checks.py    success checks and rule invariants run after each agent run
  runner.py    run every task x condition x repeat and record results
  analyze.py   aggregate results; report.py renders the Markdown report
"""
