# Troubleshooting

Find the message you see, or the problem you have, and follow the fix. If the
main menu shows a box such as "2 warnings. Tap to view", tap it to read the
messages. The most serious one comes first.

## Wi-Fi and setup

**"No Wi-Fi networks found."**
Move the booth closer to the router and select refresh. For a network that
doesn't show its name, use **Join a hidden network**.

**"Wi-Fi connected, but cloud access failed."**
The network has no internet, or it needs a sign-in page (common in hotels and
venues). Use a different network or a phone hotspot.

**The setup page won't open on my phone.**
Check that your phone is on the same Wi-Fi as the booth, not on mobile data. If
scanning doesn't work, type the address shown on the booth into the browser.
The setup code stops working once setup finishes or the booth restarts; open
a new one from **Settings → Access**.

**"Test and save" fails for cloud storage.**
Check the four values against [Cloudflare storage](cloudflare.md): Account ID,
Access Key ID, Secret Access Key and bucket name. The token needs **Object Read
& Write** on that bucket. Leave **Jurisdiction** on **Default** unless you chose
otherwise when creating the bucket.

**"Test and save" fails for the custom domain.**
In Cloudflare, the domain must be connected to `piccie-links` (not
`piccie-photos`) and show **Active**. New domains can take a few minutes. The
API token must also include `piccie-links`.

## During an event

**"Guest delivery is not ready" when I press Launch.**
Cloud storage isn't set up or can't be reached. Check Wi-Fi, then open
**Settings → Access → Open on phone or computer** and select **Test
and save** under cloud storage.

**"Upload pending" or "Your strip is saved. The booth is offline."**
The booth is offline. Photos are safe on the booth and upload by themselves
when the connection returns. Guests get no QR code in the meantime, so send them
the event's [share link](running-an-event.md#5-share-all-the-photos) afterwards.

**"Upload failed."**
Piccie retries on its own. If it keeps failing, check Wi-Fi and the cloud
settings.

**Phones struggle to scan the QR code.**
Turn up the screen brightness and avoid glare. Without a custom domain, codes
are dense because the links are long. A
[custom domain](cloudflare.md#optional-short-links-with-your-own-domain) makes
the code much simpler.

**"Camera unavailable."**
Shut the booth down, check that the camera ribbon cable is pushed fully into
both connectors, then start it again.

**I can't get out of guest mode.**
Tap the bottom-right corner five times within two seconds, then enter your PIN.

**The event says "Ended" and I can't launch it.**
Its end time passed more than 24 hours ago. Edit the event, set a later **Event
ends**, and launch again.

## After the event

**The share link stopped working.**
Links without a custom domain last seven days. Open the event's **Gallery →
Download all event strips** and select **New link**.

**"Storage low."**
The microSD card is nearly full. Delete old events you've already shared.

**"Storage fault. Photos and events will be lost after power-off."**
The booth can't use the photo storage on its card. Share any photos you still see
in the gallery, then restart the booth once: it repairs what it can as it starts.
If the message comes back, set up a new high-endurance card. Keep the old one:
photos that were not uploaded yet may still be on it, and a Linux computer can
often read them.

**"The event list was damaged and has been repaired."**
The booth lost power at a bad moment, or its card is failing. It rebuilt the list
from what it could still read. Check your events in the gallery. The damaged list
stays on the card as `/data/piccie.db.damaged-…`, and photos it could not match to
an event are in `/data/recovered-orphans`. If it happens again,
[move to a new card](advanced.md#move-to-a-new-card).

## Still stuck?

Open an [issue](https://github.com/BananaStems/piccie/issues) with what you see
on the screen and what you tried. If you have SSH access, include the output of
`journalctl -u piccie-engine -n 200`.
