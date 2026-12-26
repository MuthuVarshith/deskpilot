# Voice

Owner of: how DeskPilot listens, which speech model it uses and why.

Code: `workers/voice.py` (speech to text), `setup_voice.py` (the download), `Program.hear` in `core/main.py`, and the microphone in `desktop/src/panel.tsx`.

## 1. Rules

- **It listens only between two presses of the microphone button**, for at most 30 seconds. At any other time the panel is refused the microphone.
- **The sound never leaves the computer and is never written to a file,** the log or the database. It is forgotten when the words are known.
- **Hearing starts nothing.** The words appear in the input line. The person reads them, corrects them if needed, and presses Start.
- A spoken “yes” approves nothing.
- Heard text is treated like typed text: secrets in it are hidden before a model sees it (MODEL_GATEWAY.md).
- Speech runs in a process of its own, which has no other driver.

## 2. The model

**SraVaani 1.5**, made by ARTPARK and the Indian Institute of Science for Indian languages, licence MIT, run by sherpa-onnx (Apache 2.0). It is 502 MB and is downloaded once, without an account: `python -m deskpilot.setup_voice`, or in “Set up DeskPilot”. The version is fixed, and each file must match its SHA-256 fingerprint before it is used. The files are another person's conversion of the original to the format that sherpa-onnx reads. A fingerprint proves that the file is the one tested here, not who made it.

Compared on 26 December 2026 with 30 public recordings for each language (FLEURS, many speakers, read aloud), on a GitHub Linux machine without a graphics card. Lower is better.

| Model | Size | Wrong words: English, Telugu, Kannada, Hindi | Work for one second of speech | Memory |
| --- | --- | --- | --- | --- |
| **SraVaani 1.5** | 502 MB | 24%, 27%, 21%, 16% | 0.08 s | 1.2 GB |
| Omnilingual 300M | 366 MB | 18%, 40%, 33%, 29% | 0.13 s | 1.3 GB |
| Omnilingual 1B | 1,032 MB | 10%, 31%, 24%, 19% | 0.95 s | 2.4 GB |

SraVaani was chosen for the fewest wrong words in Telugu, Kannada and Hindi and for its speed. The percentages look worse than it is: SraVaani writes English words in English letters (“wicket”, “luxury beach resorts”) and numbers as words, and each of those counts as wrong here.

## 3. What it does wrong

- **It leaves out words.** In a made Telugu sentence “open the calculator, count twelve plus seven”, “twelve plus” was missing for two of three voices. So the text must be read before Start is pressed. This is the main reason why hearing starts nothing.
- English is its weakest language of the four for names: “invoices” became “inwayses” with one voice, and “Notepad” became “note ped”.
- It writes no capital letters and no full stops.
- **It sometimes writes a word in the letters of a fifth language.** One made Telugu voice's “తెరిచి” (open) became the Tamil “தெரு” (street), and the model then typed the wrong words. So when letters appear that none of the four languages uses, DeskPilot listens to the same sound again, with a little more or less silence around it. If that does not help, the panel says that some words were not understood well. The rule itself is tested. That it helps with real sound is NOT TESTED: the made voices say a sentence a little differently each time, and the mistake did not come back in the next proof.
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
