# Publishing the Python package

The public release workflow runs in `IDK2-HC/decision-layer`. For the existing
[PyPI project](https://pypi.org/project/decision-layer/), configure Trusted Publishing
with GitHub owner `IDK2-HC`, repository `decision-layer`, workflow `publish.yml`
and environment `pypi`.

1. Update `project.version` in `pyproject.toml` and `decision_layer.__version__` together.
2. Build the console and package, run [the release checks](development.md#tests)
   and confirm the wheel and sdist contain only public assets.
3. Publish a GitHub Release tagged `v<version>` against the verified commit.
   Mark alpha, beta and release-candidate builds as prereleases.
4. Verify the release workflow and install the exact version from PyPI in a clean environment.

Console builds generate `THIRD_PARTY_NOTICES.txt` from bundled licenses.
When dependencies change, include the generated notice file in the release.
The CI release gate installs the wheel and runs the Docker-backed demo using
the packaged assets and authenticated MCP.

[Publishing workflow](https://github.com/IDK2-HC/decision-layer/blob/main/.github/workflows/publish.yml) ·
[PyPI Trusted Publishing](https://docs.pypi.org/trusted-publishers/)
