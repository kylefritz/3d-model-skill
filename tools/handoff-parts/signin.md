- **The site needs a sign-in** (Cloudflare Access), so a plain `curl` or a web-fetch tool gets a `401`,
  not the file.
- **Signed in yourself.** If you can run commands, sign in as the person you work for:
  `cloudflared access login {{url}}` opens the normal sign-in in their browser, and once they finish,
  `cloudflared access curl {{url}}/agents.md` (or any path below) gets the file. If you speak OAuth,
  the `401` says where to sign in. Steps: {{signin_steps}}. Only people already on the site's list
  get in, and anything you post appears under their name, so ask them first.
- **In a browser they have signed in**, if you drive it: every file below is at {{url}}/ plus its path.
- **From the kit.** Can't do either? Ask them to download it from "Build on this model" in
  {{kit_place}} ([{{kit}}]({{kit}})), unzip it and give you the folder. It holds this file and
  everything under Files.
- Never ask for their password, an emailed code, a token or a key, and don't try to get round the login.
- `kit/manifest.json` lists every file with its size and SHA-256 and the commit it was built from, so
  you can tell which version you hold.
