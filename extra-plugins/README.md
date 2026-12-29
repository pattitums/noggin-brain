# Extra plugins

Plugins from other people, or your own that you keep outside the Noggin code, go here: one folder
per plugin, named by its id. The backend loads each as `app.plugins.<id>` and the dashboard
builds its tab, exactly like a built-in plugin. Everything in this folder except this file is
ignored by git, so each plugin stays its own repository.

```
extra-plugins/
  weather/
    __init__.py        # plugin = Plugin(id="weather", ...), same contract as built-in plugins
    settings.py        # WEATHER_* settings, per space
    dashboard/index.js # optional tab: { id: "weather", label, order, Panel }
    tests/             # cd backend && pytest -p tests.conftest ../extra-plugins/weather/tests
    requirements.txt   # optional extra Python packages, installed when the backend starts
    kms-plugin.json    # id, name, version, "kms" (plugin contract), author, homepage, license
```

- Install one: `python3 scripts/kms_plugins.py install <its git URL> --yes` (checks its
  kms-plugin.json and runs its tests), then `docker compose up -d --build`. It shows in the
  dashboard's Plugins tab under Extra.
- Start your own: `python3 scripts/kms_plugins.py new <id> --extra`.
- Remove one: `python3 scripts/kms_plugins.py remove <id> --yes` (or delete the folder), then rebuild.

The full guide is in [docs/plugins.md](../docs/plugins.md), "Extra plugins".
