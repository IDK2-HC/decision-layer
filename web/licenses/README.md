# Supplemental upstream license files

These version-pinned, unmodified license texts fill omissions in the npm tarballs.
The console notice generator uses them only for the exact package versions below;
other bundled dependencies use Vite's license metadata from the installed packages.

| File | Applies to | Original source |
| --- | --- | --- |
| `uiw-react-codemirror-4.25.12.LICENSE` | `@uiw/react-codemirror@4.25.12` and `@uiw/codemirror-extensions-basic-setup@4.25.12` | https://github.com/uiwjs/react-codemirror/blob/v4.25.12/LICENSE |
| `victory-vendor-37.3.6.LICENSE` | `victory-vendor@37.3.6` | https://github.com/FormidableLabs/victory/blob/v37.3.6/LICENSE.txt |

`victory-vendor` also carries D3 and internmap license files inside its npm package.
The generator appends those texts to preserve their separate notices.
