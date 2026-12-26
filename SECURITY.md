# Security policy

## Supported version

Only the latest version is supported. Fixes are published on `main`.

## Reporting a vulnerability

Please do not open a public issue. Use [private vulnerability reporting](https://github.com/Helioth/ocr/security/advisories/new) on GitHub, with the steps to reproduce the problem. Never attach a confidential document.

This is a spare-time project: there is no guaranteed response time and no bounty.

## What to keep in mind

- Documents are untrusted input. They are parsed by poppler, OpenCV, Pillow and PaddleOCR: keep these up to date.
- The application runs with your own rights, never as root, and has no network service of its own.
- The update button runs the code published on the `main` branch of this repository, after your confirmation.
- `OLLAMA_HOST` decides where the text goes when the LLM correction is on. If it names another computer, your text travels there, usually unencrypted.
