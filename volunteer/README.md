# Volunteer diagnostics

The desktop app and command-line tool share one engine and one ZIP format. Both can explain and run a session in Persian or English. They run separately from Docker and use ordinary user privileges.

## Choose what to share

Open the app or terminal program to review the available checks. You can prepare an offline report or consent to the listed HTTPS checks. A separate choice controls the optional country and provider lookup. If the lookup fails, you can continue offline or run the checks you already reviewed.

The network operator and the test services may see your requests. The lookup estimates the public network and may report a VPN or other intermediary. The output cannot prove your location. [OONI measurement risks](https://ooni.org/about/risks/)

Review the JSON before saving. You can choose a provider by name and separately choose whether to include the observed network number. Location is optional. Share a broad region or one province if you want to include it. A provider together with a province and date gives more detail about your session. The report preview shows the fields you selected.

The ZIP contains outcomes and relative timings from this session. It excludes addresses, browsing history, original packet captures, response bodies and device identifiers. If you have a saved capture of your own diagnostic session, the desktop review screen can summarize it locally. Install TShark for this optional step. The CLI accepts `--capture /path/to/your-session.pcapng`. The report includes only approved counts from matching TCP and TLS connections. DNS outcomes come from the diagnostic checks. Review the counts before saving and remove them if you prefer the ordinary diagnostic report. The tool skips the summary if the capture cannot be tied to the session.

Share the ZIP manually using the address in the project README when the organizer lists it. Email can identify the sender. The optional lab importer has a 30-day retention period for detailed reports. Files in your downloads and email have their own retention. [Project README](../README.md#submission-email) · [EFF guide to communication metadata](https://ssd.eff.org/module/why-metadata-matters)

The default profile supports offline reports. An owner-supplied build can add the approved HTTPS checks, the optional lookup and the submission address.

## Run from source

The CLI uses Python 3.9 or later. The desktop app uses Python 3.10 or later with Qt for Python.

```text
python -m volunteer --language en
python -m volunteer --language fa
python -m volunteer --list-locations
python -m volunteer --list-providers
python -m volunteer --profile path/to/approved-profile.json
python -m pip install PySide6-Essentials==6.12.1
python -m volunteer.desktop
```

Use the same Python command you used to install Qt. On macOS and Linux this is often `python3`. The primary window has the language selector and the consent controls. The terminal asks the same questions and shows the complete JSON before saving.

## Prepare an approved build

Bundle a profile with dedicated, authorized HTTPS services. Assign a new short ID whenever the endpoints or their behavior change so the lab can compare compatible reports. Leave `contact` empty to keep the submission address in the project README.

```json
{
  "id": "owner-review-v1",
  "contact": "",
  "checks": {
    "domestic": {
      "request": "https://domestic.example.org/connectivity",
      "transfer": "https://domestic.example.org/transfer"
    },
    "international": {
      "request": "https://international.example.org/connectivity",
      "transfer": "https://international.example.org/transfer"
    }
  },
  "verification_url": "https://lookup.example.org/country"
}
```

The URLs above are illustrative. Supply your own approved services before distributing a configured build. Each service or check is optional. A request check expects an ordinary HTTPS HEAD response. A download check expects at least 96 KiB of harmless content via HTTPS. Each category can read up to 96 KiB in total, even when a transfer stalls and the tool retries once. Redirects stay visible as HTTP results. The tool uses the system resolver and certificate trust.

The optional verification route should respond with a small JSON object such as `{"country":"IR","provider":"AS12345"}`. Use a two-letter country code. The provider ASN is optional. A response can describe the observed public network alone. Avoid returning identifiers such as the client's IP address. The tool records the result category, and includes the ASN only if the volunteer selects it. If an explicit system proxy is configured, the tool offers offline reporting.

Use a native build environment for each operating system and architecture. The script bundles Python, the starting profile and Qt for the desktop app. Both archives retain their required runtime files. Keep each program together with its bundled files. [PyInstaller platform guide](https://pyinstaller.org/en/stable/operating-mode.html)

```text
python -m pip install -r volunteer/build-requirements.txt
python -m volunteer.build --profile path/to/approved-profile.json --output var/volunteer-release
```

The output folder must be new. The script writes a command-line bundle, a desktop bundle and the archive hashes in `build.json`. The macOS and Linux archives preserve file modes in a tar archive. Windows uses ZIP.

There is also a Windows x64 preview that bundles the official Python 3.13 embeddable runtime and the pinned Qt wheels. Extract it on Windows and use either launcher. The portable build records whether native Windows testing has been completed in `build.json`. [Python’s embeddable package](https://docs.python.org/3.13/using/windows.html#the-embeddable-package)

The Linux desktop bundle requires a working display session and the system libraries for your Qt display plugin. For X11 that includes libraries such as XCB Cursor and xkbcommon-x11. [Qt for Linux requirements](https://doc.qt.io/qt-6/linux-requirements.html)

Keep the file hashes and signing details with the release. Public distribution requires the native platform checks and publisher signing setup for the operating systems you support. [Apple notarization](https://developer.apple.com/documentation/security/notarizing-macos-software-before-distribution) · [Microsoft distribution and SmartScreen](https://learn.microsoft.com/en-us/windows/apps/package-and-deploy/smartscreen-reputation)

## Verify the import without volunteer data

```text
python -m unittest discover -s tests -p test_volunteer.py
python -m volunteer.examples var/fictional-volunteer-reports
```

The second command creates three fictional ZIP reports offline. They are useful when the operator enables the optional lab review workflow.
