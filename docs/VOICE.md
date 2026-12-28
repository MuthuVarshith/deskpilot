# Voice

Owner of: how DeskPilot listens and speaks, which speech models it uses and why.

Code: `workers/voice.py` (speech to text), `workers/speak.py` (text to speech), `setup_voice.py` (the download), `core/talk.py` (the conversation), `Program.hear` in `core/main.py`, the microphone button in `desktop/src/panel.tsx`, and `desktop/src/talk.ts` with `finder.ts` (the open microphone and the playing). For online speech also `model_gateway/hearing.py` and `providers.py`.

## 1. Rules

These are the rules of the microphone button. Section 7 says what is different in a conversation, and section 9 what is different when an AI service listens and speaks. Sections 2 to 6 are about speech on this computer.

- **It listens only between two presses of the microphone button**, for at most 30 seconds. At any other time the panel is refused the microphone.
- **The sound never leaves the computer, unless the person switched on online speech** (section 9). It is never written to a file, the log or the database, and is forgotten when the words are known.
- **Hearing starts nothing.** The words appear in the input line. The person reads them, corrects them if needed, and presses Start.
- A spoken “yes” approves nothing.
- Heard text is treated like typed text: secrets in it are hidden before a model sees it (MODEL_GATEWAY.md).
- Speech runs in a process of its own, which has no other driver.

## 2. The model

**SraVaani 1.5**, made by ARTPARK and the Indian Institute of Science for Indian languages, licence MIT, run by sherpa-onnx (Apache 2.0). It is 502 MB, with 34 MB for sherpa-onnx and numpy, and is downloaded once, without an account: `python -m deskpilot.setup_voice`, or in “Set up DeskPilot”. The version is fixed, and each file must match its SHA-256 fingerprint before it is used. The files are another person's conversion of the original to the format that sherpa-onnx reads. A fingerprint proves that the file is the one tested here, not who made it.

Compared on 26 December 2026 with 30 public recordings for each language (FLEURS, many speakers, read aloud), on a GitHub Linux machine without a graphics card. Lower is better.

| Model | Size | Wrong words: English, Telugu, Kannada, Hindi | Work for one second of speech | Memory |
| --- | --- | --- | --- | --- |
| **SraVaani 1.5** | 502 MB | 24%, 27%, 21%, 16% | 0.08 s | 1.2 GB |
| Omnilingual 300M | 366 MB | 18%, 40%, 33%, 29% | 0.13 s | 1.3 GB |
| Omnilingual 1B | 1,032 MB | 10%, 31%, 24%, 19% | 0.95 s | 2.4 GB |

SraVaani was chosen for the fewest wrong words in Telugu, Kannada and Hindi and for its speed. The percentages look worse than it is: SraVaani writes English words in English letters (“wicket”, “luxury beach resorts”) and numbers as words, and each of those counts as wrong here.

## 3. What it does wrong when it listens

- **It leaves out words.** In a made Telugu sentence “open the calculator, count twelve plus seven”, “twelve plus” was missing for two of three voices. So the text must be read before Start is pressed. This is the main reason why hearing starts nothing.
- English is its weakest language of the four for names: “invoices” became “inwayses” with one voice, and “Notepad” became “note ped”.
- It writes no capital letters and no full stops.
- **It sometimes writes a word in the letters of a fifth language.** One made Telugu voice's “తెరిచి” (open) became the Tamil “தெரு” (street), and the model then typed the wrong words. So when letters appear that none of the person's languages (section 8) uses, DeskPilot listens to the same sound again, with a little more or less silence around it. If that does not help, the panel says that some words were not understood well. The rule itself is tested. That it helps with real sound is NOT TESTED: the made voices say a sentence a little differently each time, and the mistake did not come back in the next proof.
- **The name of an application can come out wrong,** such as “notecad” with one made Telugu voice. The model is told that words may be misheard, and which applications there are. It must write the real name in the plan, so that the person sees what it understood and can say no. If it cannot tell, it must say so in the plan or give up. The code accepts only the exact names (SECURITY_MODEL.md section 8). How well a real model does this is NOT TESTED yet.
- The heard text itself is never corrected automatically, because a guess could change what was asked.

## 4. What was tested

| What | Where | Result |
| --- | --- | --- |
| Download, fingerprint, second start without download | GitHub Linux | PASS |
| Made sentences in Telugu, Hindi and English, public Kannada recordings, through DeskPilot's own voice process | GitHub Linux | PASS. First sentence 3.7 s with loading, later ones 0.5 to 0.9 s |
| The same on GitHub's Windows Server 2025 | Windows | PASS. First sentence 6.5 s with loading, the second 3.7 s, 785 MB of memory |
| The microphone button with a pretend microphone, and a Telugu sentence through it into a task | Linux, Windows Server 2025 | PASS |
| A person's own voice, a real microphone, noise in a room | | NOT TESTED |

The made sentences come from the free program Piper (`evals/say.py`). Neither Piper nor its voices are part of DeskPilot. The comparison is `evals/voice.py`.

## 5. DeskPilot's own voice

The process `read-speak` turns one sentence of at most 160 characters into sound. It runs on this computer only, has no other driver, and keeps neither the text nor the sound. Its answer is played by the panel.

| Language | Model | Size | Licence |
| --- | --- | --- | --- |
| English, Hindi | **Supertonic 3**, by Supertone, in the version made for sherpa-onnx | 129 MB to download | OpenRAIL-M for the model |
| Telugu, Kannada, Tamil, Malayalam, Marathi, Bengali, Punjabi, Assamese, Nepali | **vits_rasa_13**, by AI4Bharat (Ashwin Sankar), converted for sherpa-onnx by Matias Lin; the women's voices of these languages (TEL_F, KAN_F and so on) in the style CONV | 123 MB | CC BY 4.0 for the model, MIT for the converter |

- **Why two.** Supertonic 3 has Hindi but neither Telugu nor Kannada, and vits_rasa_13 has no Hindi voice. Windows offers no Telugu or Kannada voice in Microsoft's [list](https://support.microsoft.com/en-us/Accessibility/windows/narrator/appendix-a-supported-languages-and-voices).
- **What the licences ask.** CC BY 4.0 asks for the credit in the table and for saying what was changed: DeskPilot changes only loudness, silence and sound rate. OpenRAIL-M allows free use, also paid, but forbids uses such as deceiving, impersonating or harming people, and asks that generated content is not passed off as human. Whoever hands the model on must pass these rules on. DeskPilot does not contain the model; each user downloads it from its publisher. The download itself contains only an MIT licence text, so the stricter terms are assumed here.
- **Words in other letters.** Neither model knows the other's letters, and an unknown letter would be left out silently. So a sentence is cut where the letters change: in “Notepad లో రాశాను” the English voice says “Notepad”. Numbers in Telugu and Kannada are said in English.
- **Length.** One answer has at most 14 seconds of sound in full quality and 21 seconds in a lower one. Longer is refused, never cut.

Heard back by DeskPilot's own ear (`evals/spoken_sentences.tsv`, `tests/test_27_real_voice.py`), 26 December 2026, GitHub's machines without a graphics card. Fourteen sentences, one run on each, so the numbers are rough. They count the mistakes of both models together, and also right words in other letters: “notepad” for “నోట్‌ప్యాడ్”, “twelve” for “12”.

| | English | Hindi | Telugu | Kannada | Memory |
| --- | --- | --- | --- | --- | --- |
| Wrong letters, Linux | 0% | 15% | 27% | 12% | 582 MB |
| Wrong letters, Windows Server 2025 | 0% | 21% | 18% | 16% | 553 MB |
| Seconds until the sound is there, Linux | 0.9 to 1.6 | 0.9 to 1.0 | 1.7 to 2.8 | 1.7 to 3.3 | |
| The same on Windows Server 2025 | 1.1 to 1.9 | 1.2 to 1.3 | 2.5 to 4.7 | 1.3 to 2.8 | |

The first sentence of a language is slower, because the model is loaded then. Telugu and Kannada need about as long to make as to say. So the words should come in short sentences, and the next one should be made while the last one is heard.

## 6. Is anybody speaking?

In a conversation, sound comes without a button for each sentence. **Silero VAD** (MIT, 0.6 MB, through sherpa-onnx) decides first whether there is a voice in it. If not, nothing is written down and the sound is forgotten. If the check itself is missing or broken, everything is written down, as with the microphone button, which does not use this check.

Tried with made noise, a clap and a tone (no voice found), and with all fourteen sentences of section 5 (none lost). It cannot tell whose voice it is: a television counts as somebody speaking.

NOT TESTED: how pleasant and clear the voices are to a person who speaks these languages, a real microphone and room, a normal laptop.

## 7. The conversation

“Talk with DeskPilot” in the panel starts it, and the same button ends it. What each spoken sentence may and may not do is owned by SYSTEM_ARCHITECTURE.md, section 8.

- **The microphone stays open from one press to the next.** The window shows it the whole time, also as the bar. It ends by itself after 3 minutes without words, and with Stop or Quit. DeskPilot never opens it by itself.
- **Only speech leaves the page.** `finder.ts` cuts out the pieces that are louder than the room, with 0.3 s before them and 0.7 s of quiet after them, at most 29 s. Everything else is forgotten at once. The pieces go to the voice process on the same computer, or, only if the person switched on online speech, to their service (section 9).
- **It listens at each pause.** After 0.24 s of quiet, in the first 12 s of a sentence, the sound so far goes to the voice process already. “Stop” and simple commands count then. If nothing more is said, the words are known when the sentence ends and are not recognised a second time.
- **What was heard is read back before it starts anything,** except a simple command that only opens, looks or scrolls (SYSTEM_ARCHITECTURE.md, section 8). Then there are 1.2 seconds to object. “No” drops it, other words replace it, and a doubtful sentence is asked for again.
- **A sign-in code can be said**, digit by digit, when a website asks for one. DeskPilot reads it back and uses it only after a “yes”. The panel shows dots, and nothing keeps it. People in the room can hear it, so the field in the panel stays there too.
- **Speaking interrupts.** DeskPilot is silent as soon as it hears a voice. If it was only a noise, it goes on where it was. Because its own voice is played by the same page, the browser's echo canceller can take it out of the microphone's sound.
- When the talk begins, DeskPilot says that it listens, and loads the speech model and both voices meanwhile. The sound of “Okay” and “Done” is made once for each language and kept in memory, so that these answers come at once.
- **It answers in the language that was spoken.** The model is told which one it is. If a proven task still ends with an answer in another language, “Done” in the spoken language comes first. This was seen once with a real model, in the film of 26 December 2026.
- One sentence is made while the last one is heard, so that the gaps are short.

The panel, the core, the agent and pretend speech models are tested together in `tests/test_33_talk_panel.py`. NOT TESTED: real speakers next to a real microphone, a noisy room, and whether the fixed Hindi, Telugu and Kannada sentences in `core/talk.py` sound natural to a native speaker.

## 8. Languages

The person ticks the languages they speak in the settings; English, Hindi, Telugu and Kannada are ticked at first. The list is `languages.py`. All of them come with the same download.

| Language | DeskPilot listens | It speaks | Its own fixed sentences |
| --- | --- | --- | --- |
| English, Hindi, Telugu, Kannada | Yes, tested (section 4) | Yes, tested (section 5) | Yes |
| Tamil, Malayalam, Marathi, Bengali, Punjabi, Assamese, Nepali | Yes. Wrong words by the maker's own measurement of SraVaani: 19% to 31% | Yes | In English |
| Gujarati, Odia | Yes, 19% and 26% by the same measurement | No. The answer is shown | In English |

- **Why not all at once.** Letters of a language that nobody speaks here are the sign that something was misheard (section 3). Each extra tick makes this check weaker.
- Hindi, Marathi and Nepali share their letters, and so do Bengali and Assamese. DeskPilot tells them apart by the ticks and by a few common words. When in doubt it takes the first one of the table.
- “Stop”, “yes” and “no” are known in every one of them. A sign-in code can be said in digits of English, Hindi, Telugu and Kannada.
- The maker's numbers are for an earlier publication of the model ([model page](https://huggingface.co/ARTPARK-IISc/SraVaani)), not for this conversion.

NOT TESTED: how well the nine new languages work, and whether their words for stop, yes and no are the ones that people use.

## 9. Online speech

Decided by Varshith Muthu on 27 December 2026: voice is **online first**. Speech through the person's own AI service is offered before speech on this computer, because nothing has to be downloaded, and it serves about 100 languages. Speech on this computer stays the private choice, and needs the download of about 790 MB. “First” means offered first. Nothing is sent until the person has read where it goes and switched it on. What may be sent and what is recorded is owned by MODEL_GATEWAY.md, section 9.

**Setting it up.** Speak or Talk without a voice opens a short card in its place. It names the service, says that the voice and DeskPilot's answers go there, that a voice cannot be masked and that the service may charge for it and keep it. If a key for a service that can listen is saved already, one press switches it on. Otherwise it asks for a key, and a button opens the page where one is made. The same card is offered after a model is connected whose service can listen. Nothing is sent before the press on “Switch on”.

- **The microphone button and “Talk with DeskPilot” use it** while it is on, whether or not the speech models are on this computer. The microphone beside a sign-in code never does.
- The settings say before and after where the voice goes, that it cannot be masked, and that the service may charge for it and keep it. The button is then called “Speak, online”. During a talk the window and the bar name the service the whole time.
- The person chooses the service and the key. DeskPilot takes the best model that it knows of the service, or the one that they name. It may be another service than the one that does the tasks; choosing it here does not allow it to get tasks. DeskPilot first sends one second of a made tone, and lets the service say “Hello”. Only if it takes the tone is the key saved and the switch on.
- It never changes quietly between the service and this computer. Switching online speech on or off ends a talk. A piece that fails is not tried another way.
- The check for foreign letters (section 3) is not used, because any language may come.
- “About 100 languages” is what the makers of the Whisper models say. How good each language is differs a lot.

**Which services.** Read in their documents in December 2026.

| Service | Listens | Speaks |
| --- | --- | --- |
| Google Gemini | Yes | Yes, by its own list in all 13 languages of section 8. It is suggested if no key is saved yet |
| OpenRouter | Yes | Yes, with Gemini's voices |
| Mistral | Yes | English, Hindi |
| Groq, Together AI | Yes | English |
| OpenAI | Yes | No. OpenAI ends the speaking models of this kind on 6 January 2027, and the new way is a different connection that DeskPilot does not have |
| Services of the user's own in OpenAI's format | Yes | No, because their voices are not known |
| NVIDIA, Anthropic, DeepSeek, xAI | No, they have no such call that DeskPilot knows | No |

Where the service has no voice for a language, or its voice fails, a voice of Windows speaks, and only one that works on this computer (`desktop/src/voice.ts`). If Windows has none either, the sentence is shown, also in the bar, for as long as it takes to read it, and what was read back can still be objected to.

**In a talk.** Section 7 holds, with these differences:

- **Sound is sent only while someone speaks.** `finder.ts` finds the pieces on this computer. Online a piece must also repeat itself as a voice does, 70 to 400 times a second, for at least 0.1 s, so that a knock, a fan or typing is not sent. Music, a television or other people in the room can sound like a voice and are sent.
- Each piece is a paid request. So the sound up to a pause is sent only in the first 3 seconds of a sentence, where “stop” and simple commands are. If nothing more is said, it is not sent again.
- Words that these services are known to write when nobody spoke, such as “Thank you for watching”, count as nothing.
- **While a website waits for the person, for a sign-in code for example, nothing they say is sent.** With the speech models on this computer, DeskPilot listens here for that time, and the code can be said and is read back by the voice here. Without them it does not listen, says so, and the code is typed. A code that is said before the website asks for one is sent like every other sentence.
- A spoken “stop” needs the internet. The Stop button and the keys do not.

**Tested** with stand-ins that speak each service's format, and in the window with a pretend microphone (`tests/test_37_online_speech.py`). **NOT TESTED:** every real service, every language, a person's voice, the voices of Windows, and how fast the answers come.
