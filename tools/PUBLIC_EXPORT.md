# Source-only export

`export_public.py` takes an exact profile policy and a privately approved manifest. Prepare each approved entry with its output path, source path, SHA-256, Git mode, and source, privacy, and license approval. A Git source entry identifies a tracked blob in the full pinned commit. An overlay entry identifies a hash-reviewed file in the separate overlay directory. [Private manifest format](../publication/manifest.schema.json)

Run the exporter from the candidate environment.

```text
python tools/export_public.py --source PATH_TO_CANDIDATE --policy PATH_TO_EXACT_POLICY --manifest PATH_TO_PRIVATE_MANIFEST --overlays PATH_TO_REVIEWED_OVERLAYS --output PATH_TO_CLEAN_OUTPUT
```

A second export to the same directory verifies its exact paths and bytes. When changing a verified output in place, supply `--previous PATH_TO_PREVIOUS_PRIVATE_MANIFEST`. The previous paths and hashes must match before deletion sync can replace the directory. Keep the approval manifests and overlays outside the public output.

Run the asset, firmware build, host, browser, and document checks from the precise exported tree. The source-only workflow requires the reviewed `release-files.txt` before it creates a ZIP and a SHA-256 file inside the job.
