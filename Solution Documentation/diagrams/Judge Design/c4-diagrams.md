# LLM Judge — C4 Architecture Diagrams

All diagrams use [Mermaid](https://mermaid.js.org/) and render in GitHub, VS Code (with Markdown Preview Mermaid Support), and [mermaid.live](https://mermaid.live).

---

## Level 1 — C4 Context

Shows the LLM Judge system in relation to its users and external systems.

```mermaid
C4Context
    title LLM Judge — System Context

    Person(researcher, "Researcher / Data Scientist", "Runs the experiment and reviews scored results")

    System(judge, "LLM Judge", "Submits RAG agent responses to a judge LLM via the Anthropic Batches API and retrieves structured quality scores")

    System_Ext(rag_experiment, "RAG Experiment", "Jupyter notebook that runs the RCBD experiment and produces the response CSV")

    System_Ext(anthropic_api, "Anthropic Batches API", "Asynchronous LLM inference API. Processes up to hundreds of requests in a single batch at reduced cost")

    Rel(researcher, judge, "Runs judge_submit.py then judge_retrieve.py", "CLI / Python")
    Rel(rag_experiment, judge, "Produces input data", "clue_temperature_RCBD.csv")
    Rel(judge, anthropic_api, "Submits batch of scoring requests; retrieves results", "HTTPS / Anthropic Python SDK")
    Rel(judge, researcher, "Returns scored CSV with RGS and per-metric scores", "judged_clue_temperature_RCBD.csv")
```

---

## Level 2 — C4 Container

Shows the internal containers (scripts, data stores) that make up the LLM Judge and how they communicate.

```mermaid
C4Container
    title LLM Judge — Container Diagram

    Person(researcher, "Researcher", "Runs both scripts")

    System_Ext(anthropic_api, "Anthropic Batches API", "Async LLM inference")

    System_Boundary(judge_system, "LLM Judge") {

        Container(submit_script, "judge_submit.py", "Python script", "Reads experiment CSV, builds batch requests with cached system prompt, submits batch, saves batch ID")

        Container(retrieve_script, "judge_retrieve.py", "Python script", "Reads batch ID, polls batch status, streams results, parses JSON scores, merges scores, writes output CSV")

        ContainerDb(system_prompt, "JudgeSystemPrompt.json", "JSON config", "Judge LLM system prompt defining the scoring rubric and output format")

        ContainerDb(batch_id_file, "batch_id.txt", "Plain text file", "Anthropic batch ID — the only coupling between submit and retrieve phases")

        ContainerDb(input_csv, "clue_temperature_RCBD.csv", "CSV (read-only)", "Experiment responses: question, answer, retrieved chunks, per run")

        ContainerDb(output_csv, "judged_clue_temperature_RCBD.csv", "CSV (written)", "Original data plus judge scores, reasoning, scored_by, and RGS columns")
    }

    Rel(researcher, submit_script, "Runs", "python Judge/judge_submit.py")
    Rel(researcher, retrieve_script, "Runs after batch completes", "python Judge/judge_retrieve.py")

    Rel(submit_script, system_prompt, "Reads and caches", "file I/O")
    Rel(submit_script, input_csv, "Reads rows with non-empty answers", "pandas read_csv")
    Rel(submit_script, anthropic_api, "POST /v1/messages/batches", "Anthropic SDK")
    Rel(submit_script, batch_id_file, "Writes batch ID", "file write")

    Rel(retrieve_script, batch_id_file, "Reads batch ID", "file read")
    Rel(retrieve_script, anthropic_api, "GET batch status; stream results", "Anthropic SDK")
    Rel(retrieve_script, input_csv, "Reads original rows for merge", "pandas read_csv")
    Rel(retrieve_script, output_csv, "Writes scored dataframe", "pandas to_csv")
```

---

## Level 3 — C4 Component: judge_submit.py

Shows the internal logical components of the submit script.

```mermaid
C4Component
    title judge_submit.py — Component Diagram

    System_Ext(anthropic_api, "Anthropic Batches API")

    Container_Boundary(submit, "judge_submit.py") {

        Component(env_loader, "Environment Loader", "dotenv / os.getenv", "Loads ANTHROPIC_API_KEY, JUDGE_MODEL_NAME, JUDGE_MAX_TOKENS from .env")

        Component(prompt_loader, "Prompt Loader & Cache Builder", "json.load + cache_control", "Reads JudgeSystemPrompt.json and wraps text in a cache_control block for Anthropic prompt caching")

        Component(csv_reader, "CSV Reader & Row Filter", "pandas", "Reads clue_temperature_RCBD.csv; filters to rows where answer is non-empty")

        Component(request_builder, "Batch Request Builder", "Python dict construction", "For each answer row, builds a BatchMessageRequest with custom_id='row_{run_id}', the cached system prompt, and user message containing QUESTION + ANSWER + CHUNKS")

        Component(batch_submitter, "Batch Submitter", "anthropic.messages.batches.create", "Submits the list of requests to the Anthropic Batches API in a single call")

        Component(id_writer, "Batch ID Writer", "file I/O", "Writes the returned batch ID to Judge/batch_id.txt for use by judge_retrieve.py")
    }

    Rel(env_loader, prompt_loader, "Provides API key and model config")
    Rel(prompt_loader, request_builder, "Provides cached system prompt block")
    Rel(csv_reader, request_builder, "Provides filtered rows")
    Rel(request_builder, batch_submitter, "Provides list of N requests")
    Rel(batch_submitter, anthropic_api, "POST batch")
    Rel(batch_submitter, id_writer, "Passes batch ID")
```

---

## Level 3 — C4 Component: judge_retrieve.py

Shows the internal logical components of the retrieve script.

```mermaid
C4Component
    title judge_retrieve.py — Component Diagram

    System_Ext(anthropic_api, "Anthropic Batches API")

    Container_Boundary(retrieve, "judge_retrieve.py") {

        Component(id_reader, "Batch ID Reader", "file I/O", "Reads Judge/batch_id.txt; exits with error if not found")

        Component(status_checker, "Status Checker", "anthropic.messages.batches.retrieve", "Retrieves batch metadata; exits cleanly if status != 'ended'")

        Component(result_streamer, "Result Streamer", "anthropic.messages.batches.results", "Streams one result object per request from the completed batch")

        Component(json_parser, "JSON Parser", "re.search + json.loads", "Extracts JSON object from judge response text using first-{ to last-} regex; handles reasoning preamble")

        Component(score_merger, "Score Merger", "pandas DataFrame ops", "Builds scores_lookup dict keyed by run_id; merges scores into original dataframe by run_id")

        Component(rgs_calculator, "RGS Calculator", "arithmetic", "Computes RGS = C1 × (C2 + C3 + C4 + C5) / 4 for each fully-scored row")

        Component(csv_writer, "CSV Writer", "pandas to_csv", "Writes merged dataframe to Judge/judged_clue_temperature_RCBD.csv")

        Component(summary_reporter, "Summary Reporter", "pandas groupby + describe", "Prints RGS statistics grouped by temperature_level and block (question type)")
    }

    Rel(id_reader, status_checker, "Passes batch ID")
    Rel(status_checker, anthropic_api, "GET /v1/messages/batches/{id}")
    Rel(status_checker, result_streamer, "Proceeds only if status = ended")
    Rel(result_streamer, anthropic_api, "GET /v1/messages/batches/{id}/results")
    Rel(result_streamer, json_parser, "Passes raw response text per result")
    Rel(json_parser, score_merger, "Passes parsed score dict keyed by run_id")
    Rel(score_merger, rgs_calculator, "Passes merged dataframe")
    Rel(rgs_calculator, csv_writer, "Passes dataframe with RGS column")
    Rel(csv_writer, summary_reporter, "Triggers summary after write")
```

---

## Diagram Notes

- These diagrams cover the **Judge subsystem only**. For the full RAG experiment architecture (including the RAG agent, retriever, and notebook pipeline), see [/References/diagrams/](../../References/diagrams/README.md).
- Prompt caching is an Anthropic-specific feature. The `cache_control: {"type": "ephemeral"}` block in the system prompt instructs the API to cache the prompt text for reuse across requests in the same batch, reducing token costs significantly for the shared rubric.
