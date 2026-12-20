# Patti

Patti is a first-aid helper for injuries, built as a submission for WINTERHACKS (WeMakeDevs × AWS Builder Center), Dec 17–20, 2026.

**The site is live at:** https://54-66-67-4.sslip.io

> Patti is a helper, not a doctor, and it can be wrong. It gives its best guess at what an injury is, how urgent it looks (care at home, see a doctor, or go to hospital now) and first-aid resources from official sources, which also includes common creams you should keep at home. No prescription medicines are suggested. **In an emergency in India, please call 112.**

## The problem

As a college student, I do have frequent issues such as cuts, or falling down while playing in the field etc. The issue is that at home, all medicines were always available - parents knew what's necessary. But out there, it is tough to keep track of what I would need, whether this injury is serious, or can I just apply a cream and get going? Patti is designed to help with that - how serious my injury is, should I go to the doctor or not, and what measures I can take if its not extremely serious. Searching online is scary and often gives conflicting answers in often hard-to-follow English, often mixed with home remedies which are myths. Patti solves that by giving first-aid steps and suggesting common creams from verified sources, without sending you to a doctor for every small scrape.

Winter makes this worse. Heaters, angithis, bonfires and New Year firecrackers mean more burns at home, and the cold brings chilblains and frostbite in the hills. So Patti covers burns (from small ones to chemical and electrical) and cold injuries in detail.


## What Patti does

- **Asks questions like a first-aid helper would.** You say what happened, and Patti asks one question at a time. It shows what it's thinking as you go: what it could be and which warning signs it has seen so far.
- **Lets you just tell it what happened.** You can also type it in your own words, in Hindi or English, and Patti fills in the answers, skipping the questions which are answered by your response. 
- **Looks at a photo (optional).** A small image model suggests the kind of injury. Patti only trusts it when it's sure and it fits what you said, and the photo is never stored.
- **Warning signs come first.** Danger questions are asked before anything else, and any warning sign always overrules the rest.
- **Tells you what to do, step by step,** with a cooling timer for burns and a pressure timer for cuts, a "find a hospital near me" link, a note for the doctor you can share on WhatsApp, along with a Listen button that reads the steps out loud.
- **Every line of advice has a source.** About 50 official pages have been referred to, and cited (NHS, St John Ambulance, British Red Cross, WHO, Indian government sources). The full app covers 40 injuries.
- **Hindi and English** are both available in the app.
- **Extras:** Myth or fact (a quiz on first-aid myths), Guess the injury (a card game where you ask Patti's questions and guess the injury - imagine you being the Akinator), a home medicine kit checklist of Indian brands, and a page that explains how Patti decides things.

## Where AWS fits

| AWS service | What it does in Patti |
|---|---|
| **Amazon Bedrock (Model: Nova 2 Lite)** | Reads "tell us what happened" in the user's own words (Hindi or English) and turns it into answers to Patti's own questions, to avoid repetition. The AI never gives the advice, only Patti's sources do. |
| **Amazon Bedrock (Model: Nova Pro)** | Translated the whole site into Hindi ahead of time. Every translation was checked by translating it back to English and verifying if it still makes sense. |
| **Amazon Polly** | Helps work the Listen button by reading the first-aid steps out loud with the Kajal voice (Indian English and Hindi). |
| **Amazon EC2** | Hosts the live site (Django + gunicorn + nginx, HTTPS through Let's Encrypt, with an Elastic IP). |

Something I tried which did not work out: having Bedrock read the photo directly. The Nova models missed a clear blister and called a gaping cut closed, so the photo is read by a small trained classifier instead. The "How Patti knows" page on the site explains it.

## How it's built

- **Backend:** Django (Python). The question engine, the injuries, the steps and the sources are all plain CSV files in `triage/data/`, so every piece of advice can be traced back to a source.
- **Photo model:** DINOv2 image features + a scikit-learn classifier, trained on two public wound datasets. It turns out to be about 88% accurate on photos it hadn't seen. It's only confident on 82% of photos, and it's right 94% of the time when it is confident. The code for it is in `classifier/`.
- **Tests:** `python manage.py test triage`

## Run it locally

You need Python 3.12+ and an AWS account with access to Bedrock (Nova 2 Lite) and Polly. Without AWS keys the app still runs, but the "tell us what happened" and Listen will not work.

```zsh
git clone <this repo>
cd winterhacks-app
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python manage.py runserver
```

Fill in `.env` before you run the server (`.env.example` explains each value). AWS keys come from your normal AWS setup (`aws configure`). Then open http://127.0.0.1:8000.

To put it on a server, see `deploy/setup.sh` (an Ubuntu EC2 instance).

## AI tools used

- **Claude Code** (Anthropic): wrote most of the code, and helped me plan and debug. The ideas for the app and also for how to approach specific parts of the program, decisions and testing were done by me.
- **Amazon Bedrock (Nova 2 Lite, Nova Pro):** inside the app, as described above.

## Credits and licences

**Medical content:** every advice line links to its source on the site. The full list is in `triage/data/sources.csv`.

**Photo model**
- [DINOv2](https://huggingface.co/facebook/dinov2-base) by Meta AI, Apache-2.0
- Training data: [external injury dataset](https://universe.roboflow.com/s-workspace-gj4hz/external-injury-final) and "wound no blister 2" (used through my own copy of it) on Roboflow Universe, both CC BY 4.0

**Photos:** 7 from Roboflow Universe, the [wound dataset](https://universe.roboflow.com/w-afwxp/wound-ebsdw) and the external injury dataset above (CC BY 4.0), and 13 from Wikimedia Commons (CC BY-SA 3.0 / 4.0). Each photo's author and licence are shown next to it on the site and listed in `triage/data/photos.csv`.

**Fonts:** [Anek Latin](https://github.com/EkType/Anek) and [Mukta](https://github.com/EkType/Mukta) by Ek Type, SIL Open Font License 1.1.

**Icons:** [Health Icons](https://healthicons.org), public domain (CC0). See `triage/static/triage/icons/CREDITS.txt`.
