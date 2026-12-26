# Which websites DeskPilot may be tried on

Owner of this list. How DeskPilot behaves on a website is in SECURITY_MODEL.md section 10.

**Rule for our own tests:** only a site whose terms and robots.txt allow a program. Invented names, no account, no order, no seat or room held, few requests, nothing hidden about being a program. A user decides for themselves where they use DeskPilot, and the site's terms count for them too.

## Real booking and ordering sites, read on 26 December 2026

None of those that could be read allows a program like DeskPilot. So no real booking site has been tried. For Booking.com only a report by others was read, because the page asks visitors to prove that they are a person.

| Site | What it says | Can we try it? |
| --- | --- | --- |
| [ixigo](https://www.ixigo.com/about/terms-of-use) | No access “through automated or non-human means, whether through a bot, script, or otherwise” | No |
| [redBus, terms for Peru](https://origin-st.redbus.in/apps/static_pages/PER/en/WebsiteTnC.html) | No robots for taking out content, no commercial use. The terms for India could not be read | No, not clear enough |
| [Busbud](https://www.busbud.com/en/terms-of-use) | No “robot, spider, scraper” | No |
| [Booking.com](https://www.booking.com/content/terms.html) | AI assistants only with written permission, according to [this audit](https://northlineresearch.org/blog/ai-shopping-agents-brand-access-audit/) | No |
| [United Airlines](https://www.united.com/en/us/fly/help-center/digital-trust-center/artificial-intelligence/third-party-ai-agents.html) | Agents that book without permission are not authorised, according to the same audit | No |
| [Choice Hotels](https://www.choicehotels.com/legal/terms-of-use) | Its [robots.txt](https://www.choicehotels.com/robots.txt) opens the site to some named AI services. Every other program must stay out of `/rates` and `/reservations`. The terms forbid reservations that are not meant | No |
| [Allbirds, a Shopify shop](https://www.allbirds.com/agents.md) | Agents are welcome, but only through the shop's own tools for agents, not by operating the page. The buyer approves the order | Not in this way |
| [Swiggy](https://github.com/Swiggy/swiggy-mcp-server-manifest) | Has its own connection for AI programs (MCP). Other programs need its permission, by a form. Cash on delivery only | Only after Swiggy agrees |
| [Zomato](https://github.com/Zomato/mcp-server-manifest) | The same kind of connection. For personal use, on request; no programs by others at present | Only after Zomato agrees |

IRCTC, MakeMyTrip and Cleartrip: their terms could not be read from here. NOT CHECKED.

## Practice sites, made for programs

They are real websites on the internet, but they sell nothing. **They are not real booking sites.**

| Site | Why it is allowed | The run stops |
| --- | --- | --- |
| [BlazeDemo](https://blazedemo.com/), a flight agency | A sample site by BlazeMeter for testing. Its robots.txt closes nothing | On the page with the card fields, before “Purchase Flight” |
| [Hotel Planisphere](https://hotel-example-site.takeyaqa.dev/en-US/index.html), a hotel | Made for learning to test with programs. It keeps everything in the browser. No load tests | On the filled form, before “Confirm Reservation” |

`python -X utf8 -m evals.sites nvidia MODEL --out FOLDER` runs both. The commit tag is `[live sites]`. The result is read from the page and from Chrome's own list of requests. Results are in PROGRESS.md.
