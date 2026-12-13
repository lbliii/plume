# Publishing plume-pages

The [publish workflow](../.github/workflows/python-publish.yml) builds the
source archive and wheel, checks their metadata and installs the wheel in a
clean environment. **Run workflow** in GitHub Actions rehearses the build
without uploading to PyPI. A push, tag creation or draft release alone
does not publish a package.

To publish, set the version in `pyproject.toml` and `src/plume/__init__.py`
and use a reviewed commit on `master`. Publish a GitHub Release with a tag
equal to `v` followed by that exact version. For example, `0.1.0rc1` uses
`v0.1.0rc1`. Mark candidates as pre-releases. Publishing a pre-release also
uploads its distributions to the real PyPI index.

The release runs the installed-wheel verification suite and packaging job
before the upload. Only the upload job requests an OIDC token. Its trusted
publisher is scoped to `lbliii/plume`, `python-publish.yml` and the `pypi`
environment, which permits `v*` tags. No PyPI token secret is needed.
The first upload creates the project from the pending publisher.
Verify both files at [PyPI](https://pypi.org/project/plume-pages/) and
install the exact version in a fresh environment before announcing it.
