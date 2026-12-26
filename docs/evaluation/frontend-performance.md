# Dashboard performance on synthetic cases

The release kept initial loads bounded and recovered missed messages on reconnect. Its median render time increased in every measured workload. With 500 available cases the first page took 331 ms, up from 292 ms. Showing all 500 took 832 ms, up from 704 ms.

## Asset size

Comparing the committed `c8ac88b` and `168ef8f` builds, JavaScript grew from 689,701 to 708,329 bytes and CSS from 43,767 to 51,015 bytes. With Python gzip level 6, the same files were 201,089 to 205,778 and 8,061 to 9,043 bytes. Node 22 reproduced the final assets exactly. No new browser runtime package was required.

## Browser measurements

Times are milliseconds, shown as the median and observed range of eight runs per build. Each nonempty list opens the first case. The list trials use one message in that case. Transcript trials use a ten-case list.

| Workload | Baseline `c8ac88b` | Release `8fc4366` |
| --- | ---: | ---: |
| Empty list | 175 (153–200) | 195 (180–225) |
| 10 cases | 224 (218–273) | 252 (248–403) |
| 100 cases | 287 (275–295) | 329 (307–524) |
| 500 cases, first page of 100 | 292 (278–305) | 331 (310–448) |
| 500 cases, all pages loaded | 704 (683–743) | 832 (732–913) |
| 100-message transcript | 267 (257–433) | 293 (283–321) |
| 500-message transcript | 397 (381–888) | 426 (416–469) |
| Append 100 messages and replay 10 duplicates | 65 (62–85) | 72 (66–76) |

**Pagination.** Each build issued one initial dashboard request with `limit=100`, plus one detail request when a case existed. Four successive Load more actions fetched 100 rows each using the prior page's timestamp and ID. All 500 IDs were unique and only the selected case requested detail. Each navigation also requested health and networks once each. Both builds retained every loaded row. The complete page contained 3,185 DOM elements on baseline and 3,776 on release. Both mounted all 500 messages in the long transcript trial.

**Event burst.** Starting with 100 messages, the fixture dispatched 100 unique `message.received` events and replayed the last ten IDs in one task. Both builds rendered exactly 200 messages before the fixture released the detail response. Each burst triggered one additional detail request. In one extended observation per build, one dashboard refresh followed within 4.45 seconds.

**Reconnect.** In a separate three-cycle check per build, the fixture marked the stream as connecting, called its error handler, appended a message to the server fixture without emitting it, then reopened the stream. Both builds retained one stream and one message listener. Both refreshed the dashboard and networks. The release reloaded the selected detail each time and displayed two, three, then four messages. The baseline kept the original message alone. Each observation followed the dashboard response by 800 ms.

## Method and limits

* The host ran Darwin 25.6.0 on an Intel Core i7-9750H with 16 GiB RAM. The test used headless Chromium 160.0.8195.19 at 1440 × 900, Node 26.15.0, Playwright Core 1.66.1 and Vite 5.4.21.
* Two loopback previews served copied `app/web/dist` builds with unchanged JavaScript and CSS. The baseline HTML omitted its two external font links. The browser blocked external requests. An isolated adaptation of [browser.cjs](../../dashboard/tests/browser.cjs) supplied synthetic Telegram cases, paged responses, detail records, health, networks and a simulated EventSource.
* Each navigation used a fresh browser context. One warm-up per workload and build was discarded. Paired trials alternated build order. Timing ran from browser navigation start until two animation frames after the expected list and transcript rows entered the DOM. The empty list used its empty-state text. Full-list time sums the initial load and four click-to-render intervals within each trial. Burst timing starts at dispatch.
* These timings include static asset loading, fixture interception and rendering on a shared machine. They do not isolate React work, measure real SSE delivery, exercise backend queries or establish production latency. Heap use, prolonged sessions, mobile hardware, live providers and external networks were outside this test.
