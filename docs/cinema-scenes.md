# Cinema Scenes

Cinema Scenes are optional shortcuts for the ways a person usually watches.
A scene has four simple parts:

- a friendly name, such as **Movie night**
- a room name, such as **Living room**
- a preferred installed player
- a broad content preference: any content, films, series or family viewing

## Using scenes

1. Open **Settings**, then **Set up Cinema Scenes**.
2. Turn on **Show my Cinema Scenes on the Orion homepage** and save the choice.
3. Add up to eight scenes.
4. Choose **Start scene** on the setup page or Orion homepage.

Starting a scene selects it and opens its preferred player. Launching a player
directly from the homepage or Windows tray clears the selected scene. Turning
Cinema Scenes off removes them from the homepage and prevents scene launches,
but keeps the saved scenes in case they are enabled again.

## Safety and privacy

Scenes are off by default. Changes and launches use Orion's protected local
forms, and scene data is validated and written atomically to
`data/profile/cinema_scenes.json`. The file is excluded from Git.

A scene stores no receiver command, network address, media title, stream URL,
playback history or private key. It opens a player through Orion's shared
player list. Any display, Windows audio or receiver action still depends on
the existing opt-in setup, hardware capability checks, verification and
recovery checkpoints. The room and content fields are friendly preferences;
they do not create new device permissions.
