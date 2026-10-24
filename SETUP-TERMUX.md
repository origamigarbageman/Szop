# Szop – Termux setup & first push (copy-paste)

These commands assume:

- Termux + `termux-setup-storage` already done
- The project folder will live at `~/storage/downloads/Szop`
- GitHub repo: https://github.com/420garbage420/Szop
- Git email: 420garbage420@gmail.com

Run the blocks one after another.

---

## 1. Install packages

```bash
pkg update -y && pkg install -y git gh openssh
```

---

## 2. Create / empty the project folder

```bash
mkdir -p ~/storage/downloads/Szop
cd ~/storage/downloads/Szop
```

If you already have the extracted sources there, skip the next block.  
Otherwise copy the whole `Szop` folder (the one that contains `www/`, `android/`, `.github/`) into that path first.

---

## 3. Git identity (once)

```bash
git config --global user.name "420garbage420"
git config --global user.email "420garbage420@gmail.com"
```

---

## 4. Login to GitHub (once)

```bash
gh auth login
```

Choose:

- GitHub.com  
- HTTPS  
- Login with a web browser (or paste a token)

---

## 5. Initialise the repo and push

```bash
cd ~/storage/downloads/Szop

git init
git branch -M main
git add .
git status
git commit -m "Initial Szop: package com.szop.chat + advanced JS scripts with real save states"

# create the remote if it does not exist yet, or just add it
gh repo create 420garbage420/Szop --public --source=. --remote=origin --push
```

If the repo already exists on GitHub and is empty:

```bash
cd ~/storage/downloads/Szop
git remote add origin https://github.com/420garbage420/Szop.git
git push -u origin main
```

If it already has content and you want to overwrite:

```bash
git remote add origin https://github.com/420garbage420/Szop.git
git push -u origin main --force
```

---

## 6. Trigger the APK build

After the push, GitHub Actions will run automatically.

- Open https://github.com/420garbage420/Szop/actions  
- When the job finishes, download the artifact **szop-apk** or grab the Release asset **szop.apk**

Install on device (debug key is fixed so updates keep your model):

```bash
# from Termux or any file manager
# then open the APK
```

---

## 7. Later updates (after you edit files)

```bash
cd ~/storage/downloads/Szop
git add .
git commit -m "Describe your change"
git push
```

The workflow rebuilds and publishes a new Release every push.

---

## Quick reference – package rename already done

| Old | New |
|-----|-----|
| `com.daniel.localchat` | `com.szop.chat` |
| directory `com/daniel/localchat` | `com.szop.chat` |
| APK name `local-chat.apk` | `szop.apk` |
| root project name LocalChat | Szop |

No further “Daniel → Szop” patches are required.
