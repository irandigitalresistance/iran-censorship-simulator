# Adding a research extension

Data, software and observations have separate lifecycles. A paper with an incomplete design can be cataloged before any model is available. An installed model can generate a reproducible synthetic result without affecting historical evidence.

## Add a method

1. Choose an unused numeric ID under [methods](../evidence/access-methods/methods). Copy an existing `method.json` and update its ID, family, name, aliases, description, limits, diagram and HTTPS references. Preserve earlier names as aliases when renaming a record.
2. Keep the grade unverified until there is specific field evidence. Add a dated observation only when supported by a source. The UI derives the number of observations from real records. A blank historical record needs no placeholder.
3. Link a reviewed project revision in [projects.json](../evidence/access-methods/projects.json). A build file digest is a static check. Give each distinct implementation its own results and keep engine and wrapper compatibility separate.
4. To add reading notes, associate the method with existing source URLs in [studies.json](../evidence/review/studies.json). One group can include a paper and its preprint. Keep them separate from measurements. Adding a group leaves the automated title screen reproducible.
5. Run `python3 -m unittest discover -s tests` and rebuild the lab image. Legacy numerical links continue to work. Removing a new record reverses the catalog change once references to it have been removed.

## Add software

Use a separate directory under `extensions` with a lowercase ID and API version 1. The manifest declares a version, kind, input, output, resource limits and permissions. Review all source before enabling a package. `python3 -m lab extensions check NAME` validates the manifest and prints a digest of its bytes and executable asset. Add that digest under its ID in [enabled.json](enabled.json) to approve the reviewed version. Recheck the digest on every update. Rebuild the image to install it in the dashboard. Removing an approval disables the package after rebuild. The CLI reads host files directly.

| Kind | Example | Contract |
| --- | --- | --- |
| Model | [papers](papers/manifest.json) and [observations](observations/manifest.json) | Declare ordered observation labels per method. A missing observation and a known absence stay distinct. The first approved checklist for a method takes precedence. |
| Simulator | [delayed](delayed/adapter.py) | Reads synthetic timed cases on standard input, returns JSON. Runs in a separate local Docker process. |
| Worker | [outcomes](outcomes/adapter.py) | Reads selected aggregate counts, cells and latency. Returns a custom analysis as JSON. |
| Panel | [delivery](delivery/panel.html) | Uses one `__AGGREGATE_JSON__` placeholder for the selected summary. Rendered inside a sandboxed frame. |
| Network adapter | [xray](xray/manifest.json) | Built-in fixed peers only. New live network protocols still require a reviewed integration with the topology and lifecycle. |

The browser cannot launch Docker workers. The two host worker types use a local, already built lab image, no network, a read-only filesystem, no host mounts, a non-root identity, 64 MiB, 0.25 CPU and a 20-second deadline. Those resources are in addition to the default 18 services. Only reviewed code belongs here. Data packages never execute code on import.

## Try an example

~~~sh
python3 -m lab extensions list
python3 -m lab extensions simulate 55 --states yes yes unknown
python3 -m lab extensions run delayed < extensions/delayed/example.json
unzip -p recording.zip comparison.json | python3 -m lab extensions run outcomes
~~~

The example times in [delayed](delayed/example.json) are synthetic inputs. The published [Collage](https://conferences.sigcomm.org/sigcomm/2010/papers/sigcomm/p471.pdf) and [SWEET](https://experts.illinois.edu/en/publications/sweet-serving-the-web-by-exploiting-email-tunnels/) designs motivate the order of the carrier and content checks. This simplified model ends at the first missing observation, interruption or exceeded deadline. It implements no carrier network, encryption or live transfer.

For a reviewed simulator, store a checked example output under `evidence/review/model-ID.json` to show a delivery timeline. The dashboard checks the package digest and method ID before showing it. Keep the historical counts unchanged. Existing recordings remain readable with a panel disabled.

## Upgrade and rollback

Finish any active run first. Keep a backup of the existing data directory and use a separate project, private network range, loopback port and data directory for validation. The storage changes use the existing version 3 run format with optional comparison fields. Older runs have one recorded trial per cell and may lack build identity. Use the same image, catalog and roster to resume an interrupted batch. To roll back, restore the previous image and its matching data backup. Preserve new recordings separately before switching back.
