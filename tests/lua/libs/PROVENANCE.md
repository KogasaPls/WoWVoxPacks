# Vendored libraries

The harness runs the real libraries, not stand-ins, so a change in how LibSharedMedia keys or
callbacks behave shows up here. They are vendored rather than read from a WoW install so the
harness runs on a CI runner.

All three are verbatim copies, with only CRLF line endings normalised to LF. Upstream for all
three is [WoWAce](https://www.wowace.com). LibSharedMedia-3.0 and CallbackHandler-1.0 come from
`https://repos.wowace.com/wow/libsharedmedia-3-0/tags/v12.1.4/`. That tag bundles an older LibStub,
so LibStub comes from the `libs/` folder of the CurseForge release of
[SharedMedia_Causese](https://www.curseforge.com/wow/addons/sharedmedia-causese).

| Path | Version | Licence |
| --- | --- | --- |
| `LibStub/LibStub.lua` | LibStub r2 (`$Id: LibStub.lua 103 2014-10-16 03:02:50Z mikk $`) | Public Domain, per the file header |
| `CallbackHandler-1.0/CallbackHandler-1.0.lua` | CallbackHandler-1.0 r8 (`$Id: CallbackHandler-1.0.lua 26 2022-12-12 15:09:39Z nevcairiel $`) | Ships with Ace3 under its permissive Ace3 licence |
| `LibSharedMedia-3.0/LibSharedMedia-3.0.lua` | LibSharedMedia-3.0 12.0.0 v5 (tag v12.1.4), by Elkano and funkehdude | LGPL v2.1, per the file header |

To refresh one, replace the file with the newer upstream copy and update the row above. Do not
edit these files: the point is that they behave exactly as they do in the game.

`../support/nsrt.lua` vendors an excerpt of Northern Sky Raid Tools rather than the whole addon;
its own header records the version and source files.
