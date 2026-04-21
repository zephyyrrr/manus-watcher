# manus-watcher Architecture

## Purpose

**manus-watcher** is a Windows-first local daemon that continuously polls both Manus and GitHub so the operator does not miss task completions, credential requests, or failures. The design avoids webhooks, public tunnels, and third-party relay services by relying entirely on local polling, local state, and local notifications.

## Problem model

The target workflow has two failure modes. First, Manus may finish work and push code to a `manus/*` branch while an external cron-based monitor misses the event. Second, Manus may pause in a `waiting` state because it needs a credential, confirmation, or reply, and unattended jobs then stall indefinitely. The daemon therefore needs to observe both the **task plane** and the **repository plane**.

| Concern | Local source of truth | Detection method | Operator action |
|---|---|---|---|
| Task completion | Manus task status | Poll task list and task detail for status transitions into `stopped` | Open task URL, open compare view, inspect branch |
| Stalled task | Manus task status | Poll task list for transition into `waiting` | Show urgent toast, optionally open task URL, capture local credential note |
| Task failure | Manus task status | Poll task list for transition into `error` | Show failure toast and link to task |
| Code ready | GitHub branch heads | Poll `manus/*` branches and compare head SHAs | Open branch or compare against base |
| Missed branch push | Local persisted state vs current remote SHA | Compare saved SHA with latest SHA | Emit catch-up notification |

## Local-only architecture

The system is composed of a single long-running daemon process, a local configuration file, a local state database, and a small command-line interface for setup and inspection.

| Component | Responsibility |
|---|---|
| `manus_watcher.daemon` | Main loop, scheduler, graceful shutdown, state transitions |
| `manus_watcher.providers.manus` | Poll Manus task APIs and normalize task objects |
| `manus_watcher.providers.github` | Poll GitHub branch and commit APIs for `manus/*` heads |
| `manus_watcher.correlator` | Match task events to repository events using configurable heuristics |
| `manus_watcher.notifications` | Emit Windows toast notifications and console fallbacks |
| `manus_watcher.credential_prompts` | Detect waiting states and create local prompts for PAT/API key follow-up |
| `manus_watcher.state_store` | Persist prior task states, branch SHAs, and deduplication markers |
| `manus_watcher.cli` | Initialize config, validate credentials, run once, run continuously |

## Correlation strategy

The daemon cannot assume a perfect built-in mapping between Manus task IDs and GitHub branches, so correlation is designed as a set of layered heuristics rather than a hard-coded rule. The first layer watches all configured repositories for `manus/*` branch movement. The second layer watches all recent Manus tasks created by the configured API key. The third layer tries to match branch names, task titles, timestamps, and optional local registry entries that can be created when the operator launches a task intentionally through the CLI later.

This means the first usable version works immediately for passive monitoring, while still allowing future enhancement into launch-time registration without breaking compatibility.

## Credential-handling approach

The daemon does not store secret values in source control. Instead, it supports environment variables, a local `.env` file, and optional interactive prompting. When a task enters `waiting`, the daemon raises a toast and records a local prompt entry. For credentials such as a GitHub Personal Access Token or Manus API key, the setup command asks the operator explicitly rather than assuming prior storage. This follows the requirement to prompt for a PAT when one is needed.

## Windows-first operations

The primary target is Windows 11, so the daemon should run correctly under Python on Windows and use PowerShell toast notifications via `New-BurntToastNotification` when available. Documentation should include PowerShell commands first where appropriate, with macOS and Linux equivalents shown as secondary options. The daemon itself should remain cross-platform enough to allow development and CI on non-Windows systems.

## Repository deliverables

The repository should include the Python package, setup and run scripts, a sample configuration, a sample `.env` file, a PowerShell installer, a Windows Task Scheduler registration helper, tests for normalization and deduplication logic, and clear push instructions for `github.com/a-programmers-programmer/manus-watcher`.
