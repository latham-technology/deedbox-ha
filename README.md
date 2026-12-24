<img src="https://raw.githubusercontent.com/latham-technology/deedbox-ha/main/custom_components/deedbox/brand/icon.png" alt="" width="96" height="96">

# Deedbox for Home Assistant

See what your home needs in Home Assistant, and check it off there. [Deedbox](https://getdeedbox.com) keeps your home's maintenance schedule, records and property tax; this integration shows what's due.

Home Assistant calls Deedbox every 15 minutes. Deedbox never connects to your Home Assistant.

## Install

You need Home Assistant 2026.9 or newer and a Deedbox account.

1. [Open this repository in your Home Assistant](https://my.home-assistant.io/redirect/hacs_repository/?owner=latham-technology&repository=deedbox-ha&category=integration) and download it. Before Home Assistant 2026.11, this needs [HACS](https://www.hacs.xyz) and a restart afterwards.

   [![Open Deedbox in the Marketplace on your Home Assistant](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=latham-technology&repository=deedbox-ha&category=integration)

2. Open [Deedbox's integration settings](https://getdeedbox.com/settings/integrations) and choose **Connect Home Assistant**. Copy the token; it's shown once. Only an owner of the household can make one.
3. [Add Deedbox to your Home Assistant](https://my.home-assistant.io/redirect/config_flow_start/?domain=deedbox) and paste the token. It's also under **Settings → Devices & services → Add integration**.

To install by hand instead, copy `custom_components/deedbox` into the `custom_components` folder beside your `configuration.yaml` and restart.

## What you get

Each household is a device named after it, and its entities start with that name. For a household called Maple Street:

| Entity | Shows |
| --- | --- |
| `sensor.maple_street_overdue_tasks` | How many tasks are overdue |
| `sensor.maple_street_tasks_due_soon` | How many are due in the next 14 days |
| `sensor.maple_street_next_task` | The next task, with its due date and home |
| `sensor.maple_street_next_property_tax` | When the next unpaid property tax bill is due, with its amount |
| One sensor per usage-based task | How much of its interval is used, in percent |
| `sensor.maple_street_main_house_estimated_value` | The latest value of the home called Main house, with its date and source |
| `sensor.maple_street_main_house_adjusted_basis` | That home's adjusted cost basis |
| `todo.maple_street_tasks` | Tasks that are overdue, due within 30 days, or used up |

Check a task off the to-do list and Deedbox logs it as done today and schedules the next one. The history shows who did it as "Home Assistant User", with your Home Assistant name in brackets; automations have no name to show. Add, rename or reschedule tasks in Deedbox.

Every home in the household gets its own estimated value and adjusted basis, in US dollars and with history, matching your Deedbox dashboard. Estimated value stays unknown until Deedbox has one. A value estimate is not an appraisal, and adjusted basis is an estimate to bring to a CPA, not tax advice.

Anyone who can sign in to your Home Assistant can see these amounts. To leave them out, open the sensor's settings and turn off **Enabled**.

## More than one household

Make a token in each household and add Deedbox once for each. Each gets its own device, sensors and to-do list.

Renaming a household in Deedbox renames its device the next time Home Assistant restarts. Entity IDs stay the same, so automations keep working.

## Send usage to Deedbox

The `deedbox.record_usage` action adds to a usage-based task, such as a filter you change every 300 hours the fan runs. Send the amount since the last reading, not a running total. This sends each day's run time from a [History stats](https://www.home-assistant.io/integrations/history_stats/) sensor:

```yaml
automation:
  - alias: Send furnace hours to Deedbox
    triggers:
      - trigger: time
        at: "23:59:00"
    actions:
      - action: deedbox.record_usage
        target:
          entity_id: sensor.maple_street_replace_hvac_filter
        data:
          amount: "{{ states('sensor.furnace_hours_today') | float(0) }}"
```

A reading of 0 is ignored. If Deedbox can't be reached, the action fails with an error and the reading isn't saved for later.

## Anonymous usage

Setup asks whether to share anonymous usage, which helps us decide what to improve. It's on unless you turn it off, and you can change it anytime: go to **Settings → Devices & services → Deedbox** and choose **Configure** beside your household.

When it's on, the integration reports to Umami, analytics we host ourselves, once a day and when Home Assistant starts, and each time a task is checked off or a usage reading is sent. A report has the event's name, the integration and Home Assistant versions, and a random ID that counts installs. No personal information is shared, and no details about your home, your tasks or anything else in Home Assistant. Umami works out an approximate location from your IP address and doesn't keep the address. Turning it off deletes the random ID.

## If something goes wrong

- **Deedbox didn't recognize this token:** it was copied incompletely or revoked. Make a new one in [Deedbox's integration settings](https://getdeedbox.com/settings/integrations).
- **Deedbox doesn't allow this token to connect Home Assistant:** it was made for something else, such as a calendar. Use **Connect Home Assistant** in [Deedbox's integration settings](https://getdeedbox.com/settings/integrations). It can also mean your plan doesn't include Home Assistant.
- **Couldn't reach Deedbox:** Home Assistant keeps trying, and the entities come back on their own.

## Remove

Go to **Settings → Devices & services → Deedbox**, open the menu beside your household and choose **Delete**. Then revoke the token in [Deedbox's integration settings](https://getdeedbox.com/settings/integrations).

## Development

With Python 3.14:

```bash
pip install -r requirements_test.txt ruff
pytest
ruff check . && ruff format --check .
```

The address Deedbox is reached at is `BASE_URL` in `const.py`. To try the integration against a development server, change it there and don't commit it.

Deedbox's summary says where anonymous usage goes, so that changes in Deedbox's settings, not here.

If Deedbox moves, change `BASE_URL` and the links in this file, and release. Connections don't store the address, so each household switches when it updates and keeps its token. Until then it calls the old address, so keep the API answering there; a redirect isn't followed.

Start each commit subject with what kind of change it is. Every push to `main` updates a draft [release](https://github.com/latham-technology/deedbox-ha/releases) that lists the changes since the last one in these sections:

| Prefix | Section |
| --- | --- |
| `feat:` | ✨ New features |
| `fix:` | 🐛 Bug fixes |
| `enhancement:`, `refactor:`, `perf:`, `test:` | 🚀 Enhancements |
| `build:`, `ci:`, `chore:` or none | 🧰 Maintenance |
| `docs:` | 📚 Documentation |

An `!` before the colon, as in `feat!:`, puts it under 🚨 Breaking changes. Home Assistant shows these notes before an update, so write subjects people using the integration can follow.

To release:

1. Set `version` in `manifest.json` to the draft's version and push it as `chore(release): 0.2.0`, which stays out of the notes.
2. Wait for the Validate, Tests and Release Drafter workflows to pass.
3. Publish the draft. Its tag has to match `manifest.json`.
