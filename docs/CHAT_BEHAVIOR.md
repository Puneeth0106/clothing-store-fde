# Shopping assistant contract

`POST /chat` accepts a JSON object with a string `message` of at most 4,000
characters. Wrong types and oversized messages return HTTP 422. An omitted or
blank message returns the existing prompt to type a message without provider calls.

The two input guards run concurrently under one 10-second deadline. Only two
explicit `False` verdicts allow the shopping agent to run. Prompt-injection scores
must be finite numbers in [0, 1]; scores at or above 0.5 block. Policy verdicts
must contain integer `violation` 0 or 1, a string-or-null category and a nonblank
string rationale. Invalid responses, provider errors and timeouts block the request.

The agent has a 30-second deadline. Its nonempty string reply goes through the
output policy guard with a separate 10-second deadline. Unavailable or invalid
output screening discards the generated reply and all product results. Refusals
and generic agent-error replies preserve the HTTP 200 response shape with null
`data`. Cancellation by the caller still propagates.

`search_products` accepts categories men, women and kids after trimming and case
normalization. Prices must be strict nonnegative integers, with minimum no greater
than maximum. Invalid filters ask the model to correct its tool arguments before a
catalog query. Keywords are escaped literal substrings. At most eight products are
returned per search. Only the most recent successful search results are included;
an empty later search clears earlier products. Each chat gets separate dependencies.
Images use product-image URLs and internal `_id`/embedded image data are removed.

## Verification

Offline tests exercise actual FastAPI HTTP validation, the Pydantic AI function-model
loop, tool argument validation/retry, mongomock catalog queries, guard response
decoding, provider exceptions, deadline cancellation, empty responses and payload
suppression. Model outputs and safety verdicts are controlled, so these tests do not
establish real provider classification accuracy or resistance to adversarial prompts.
Pydantic AI is pinned to the version exercised by these tests.

No live Groq/Portkey, MongoDB, Google sign-in, Logfire, storefront, online evaluator,
complete production dependency installation, container or deployment check is implied.
The existing architecture image predates these tests and marks only import coverage.
The final integration segment should revisit it if its coverage labels are updated.

Deadlines bound coroutine waits, not a blocking MongoDB call already running in a
worker thread. They are not provider cost, token, concurrency or request-body limits.
The output guard screens reply text; it does not classify product metadata. Catalog
contents remain trusted, and model factuality is not independently verified. Existing
header-based admin trust and cart/order isolation remain prototype limitations.
