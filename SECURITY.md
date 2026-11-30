# Security

Library Sorter for Steam edits local Steam files and talks only to Steam's public web endpoints (and GitHub for the update check). It never asks for your Steam password.

## Reporting a problem

Please report vulnerabilities privately through GitHub: the **Security** tab of this repository, then **Report a vulnerability**. Please do not open a public issue for a security problem.

## Verifying a download

Every release file is built by GitHub Actions from the tagged source and comes with a build attestation:

```
gh attestation verify LibrarySorter-Setup-1.0.exe --repo Gecons/libsort
```

`SHA256SUMS.txt` is attached to each release as well.
