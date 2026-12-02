# Security Policy

## Supported Versions

`chof-kernel` is currently in alpha (`0.1.x`). Security fixes are applied to the
latest commit on the `main` branch.

| Version | Supported          |
|---------|--------------------|
| 0.1.x   | :white_check_mark: |

## Reporting a Vulnerability

Please **do not** report security vulnerabilities through public GitHub issues.

Report vulnerabilities privately using GitHub Security Advisories:

- <https://github.com/Wolfgangrush/chof-kernel/security/advisories/new>

When reporting a vulnerability, please include:

- A clear description of the issue and potential impact
- Steps or a minimal proof-of-concept to reproduce the issue
- Affected version or commit

## Scope

Security reports are especially welcome for:

- Gate state-machine bypasses or unsafe fallback behaviour in `chof_kernel.kernel`
- Cryptographic signature or hash-chain verification flaws in `chof_kernel.audit`
- Verification tool issues that could allow undetected tampering or truncation

> Note: This Python implementation is an alpha reference implementation. See
> [`README.md`](README.md) § Threat model for documented security boundaries.
