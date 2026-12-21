# HA Data Removal

Free, self-hosted data-broker removal as a Home Assistant add-on: paced
jurisdiction-correct deletion letters (Minnesota MCDPA first), opt-out form
automation for people-search sites, statutory deadline clocks, reply
classification, and a WAITING-ON-YOU queue for confirm-clicks / CAPTCHAs /
attestations (never auto-clicked, never auto-attested).

Install: HA Settings -> Add-ons -> Add-on Store -> menu -> Repositories ->
add `https://github.com/Mack437/ha-data-removal`, then install "Data Removal".

Dry-run is ON by default; nothing sends until you turn it off. See
[data-removal/DOCS.md](data-removal/DOCS.md).

## Credits
Clean-room implementation inspired by, with thanks to:
- [gary23w/f-ck_data_brokers](https://github.com/gary23w/f-ck_data_brokers) (MIT) - legal-letter engine concept, MN template idea
- [k7cfo/remove-your-data](https://github.com/k7cfo/remove-your-data) (Apache-2.0) - deadline clocks, WAITING-ON-YOU queue, confirm-link domain verification
- [stephenlthorn/auto-identity-remove](https://github.com/stephenlthorn/auto-identity-remove) (MIT) - form-automation concept
- digisamroc/eraser was reviewed but NOT used (no license file).

## License
MIT for this project's code; see LICENSE and NOTICE.
