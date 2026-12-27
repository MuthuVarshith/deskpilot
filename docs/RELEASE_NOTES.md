# DeskPilot 0.1.0

The first release. DeskPilot is a Windows desktop agent that proves what it did: an AI model proposes each action, a separate part checks it, asks you when needed, carries it out, and then reads the application again.

## What is in it

- Tasks typed or spoken in English, Hindi, Telugu and Kannada. Speech is turned into text on your computer.
- A spoken conversation, if you switch it on: DeskPilot reads back what it heard, leaves time to object, and answers aloud. The voices run on your computer. A spoken yes never answers an approval or a payment.
- Short commands such as "open Chrome" or "scroll down" without an AI model, in the four languages.
- Mouse and keyboard work in Notepad, Calculator and File Explorer, with a visible pointer.
- Websites in your own Chrome, in a tab of DeskPilot's own.
- A plan before the start, a recording of a run if you ask for it, and tasks at a set time.
- A proven task is saved by itself. The next time it runs from its saved steps, without the AI model as long as they fit.
- Stop, by button and by shortcut. It blocks the next action. It cannot take back one that was already sent.

## Payment safety fix

A safety check found gaps in the first version of the website tools. They are closed in this release. If you have an earlier installer, do not use it on shopping or booking sites.

- More buttons that pay or place an order are recognised and refused, such as "Finalise my booking", "Agree and book" and the names of payment services. The text on a button is read too, not only the name it gives to screen readers. Headings, tabs and choices with such words and an amount are refused as well.
- On a page that shows an amount to pay, short links and clickable text such as "Continue" are asked about like buttons.
- The security code of a card (CVV, CVC) is never treated as a sign-in code.
- A page that arrives without https is not shown to the AI model, and nothing is typed or pressed there.
- A site that you named as one to avoid is not opened as if you had agreed to it.
- When the end of a web task is checked, whole words and numbers are compared.

The lists of words are not complete, and a page can disguise a paying button. Do not let a site keep a card that pays without a code. The rules are in [SECURITY_MODEL.md](https://github.com/MuthuVarshith/deskpilot/blob/main/docs/SECURITY_MODEL.md), section 10.

## Before you install

- Windows 10 or 11 on a normal (x64) processor. No administrator rights are needed.
- **The installer is not signed.** Windows warns about an unknown publisher: "More info", then "Run anyway". Compare the file with the SHA-256 text next to it:
  `Get-FileHash DeskPilot-Setup-0.1.0.exe`
- New tasks need an AI model: your own API key for one of ten well-known services or any service with an OpenAI-style address, or a model on your own computer (Ollama, LM Studio, llama.cpp). Choose it in "Set up DeskPilot" or in the panel under Details.
- A provider's own terms apply. NVIDIA's trial terms, for example, exclude production use and personal or confidential data.

## Not tested

- Windows 10 and 11 with the installer. The tests ran on GitHub's Windows Server 2025 machines, and there was one short try on a Windows 11 laptop without an AI model.
- Saving a key from the panel on Windows, and websites in Microsoft Edge, which DeskPilot takes where Chrome is missing.
- Any AI service other than NVIDIA with its real service. The others were tried only against stand-ins that speak their format.
- A person's own voice, a real microphone and real speakers. The fixed Hindi, Telugu and Kannada sentences were not checked by a native speaker.
- A real shop or booking site beyond its first page. The one try, at Dick Smith, ended at a CAPTCHA.

All measured results, failures included, are in [SCORE.md](https://github.com/MuthuVarshith/deskpilot/blob/main/docs/SCORE.md) and [PROGRESS.md](https://github.com/MuthuVarshith/deskpilot/blob/main/docs/PROGRESS.md).

Made by Varshith Muthu, muthuvarshith290@gmail.com.
