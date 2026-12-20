# Release plume-pages on PyPI

Publishing a GitHub Release uploads the package to the real PyPI index.
This includes releases marked as pre-releases. To practice the build
without uploading, choose **Run workflow** in
[Publish Plume to PyPI](../.github/workflows/python-publish.yml).

## Before publishing

1. Set the same version in [pyproject.toml](../pyproject.toml) and
   [the Python package](../src/plume/__init__.py). Review the change on
   `master`.
2. Run the workflow manually. It builds the source archive and wheel,
   checks their metadata and installs the wheel in a clean environment.
   Check that the installed package reports the expected version.
3. Draft the GitHub Release at the reviewed commit. Prefix the exact
   package version with `v` for the tag. For example, `0.3.2` maps to
   `v0.3.2`. Mark a release candidate as a pre-release. A push, a tag or
   a draft alone leaves PyPI unchanged.

## Publish and verify

Publish the release when the distributions are ready for users. The
release workflow waits for installed-wheel verification and the packaging
job before uploading. Only the upload job requests an OIDC token. The
trusted publisher is scoped to `lbliii/plume`, `python-publish.yml` and
the `pypi` environment, which permits `v*` tags.

Find both files on [PyPI](https://pypi.org/project/plume-pages/). In a
new Python 3.14 environment, install the exact version you released and
run the [first page example](../README.md#render-your-first-page) before
announcing it.

For changes to the published website, use the [website guide](../site/README.md).
