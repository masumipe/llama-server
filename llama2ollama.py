    1.  Work with `llama-server` endpoints (already mostly doing this, but needs verification).
    2.  Return running model's metadata in the *Ollama model list* format (specifically the `api/tags` and `api/ps` endpoints).
    3.  Incorporate metadata from environment variables (already exists but needs to be integrated well with the dynamic `llama-server` info).

*   `LLAMA_SERVER_URL`: The target server.
*   `LLAMA_ADVERTISE_MODELS`: List of models to present in `/api/tags`.
*   `LLAMA_MODEL_DETAILS`: JSON string of model metadata.
*   `LLAMA_MODEL_DETAILS_FILE`: JSON file path for metadata.

*   `/api/tags`: Needs to list models.
*   `/api/ps`: Needs to list currently loaded models.
*   `/api/show`: Needs to provide specific details for a model.

*   *Current Logic:* `_tag_entry` takes `name` and `overrides`. It creates a dict with `name`, `model`, `size`, `digest`, and `details`.
*   *The Problem:* `llama-server` doesn't know about the "size" or "digest" of the models in the way Ollama does unless we provide it. The current code uses `overrides.get(name, {}).get("size", 0)`.
*   *The Goal:* If we are "advertising" a model, we should include its size, digest, and metadata. If we are just listing "loaded" models, we might not have exact size/digest info without hitting the filesystem.

*   *Refinement Strategy:*
    *   The `_tag_entry` should be the source of truth for an Ollama-formatted model object.
    *   If the model is in `LLAMA_ADVERTISE_MODELS`, we use the metadata provided in `LLAMA_MODEL_DETAILS`.
    *   If the model is just a running model from `llama-server` (not in the advertise list), we try to provide a dummy/best-effort metadata.

*   *Detailed Metadata:* The user wants `details` to look like the Ollama model list metadata.
    *   Ollama `details` usually contains: `format`, `family`, `families`, `parameter_size`, `quantization_level`, `parent_model`.

*   **Step 1: Improve Configuration Loading.**
    Make sure `_load_model_details` and `_advertise_list` are efficient. Since these are static (or semi-static) during the lifetime of the process, we can load them once or once per request. Loading once at start is better for performance.

*   **Step 2: Standardize `_tag_entry`.**
    The `_tag_entry` should take the name and a dictionary of `overrides`.
    If `overrides` is empty, we use default "unknown" values.

*   **Step 3: Update `/api/tags`.**
    If `LLAMA_ADVERTISE_MODELS` is set, we show *those* models (simulating they are available).
    If not, we show the `loaded` models.

*   **Steps 4: Update `/api/ps`.**
    This should show the models currently running in `llama-server`.

*   *Issue:* The user wants "returning running model's meta data in ollama model list meta data format".
*   *Constraint:* `llama-server` doesn't tell us the size of the model on disk easily via a simple API call without knowing the file path.
*   *Solution:* The `LLAMA_MODEL_DETAILS` env var is the primary way to "fake" the metadata to make the proxy look like a real Ollama instance. If a user provides a size/digest in `LLAMA_MODEL_DETAILS`, it should show up there.

*   `_load_model_details` -> returns a dict of `{model_name: {details...}}`.
*   `_advertise_list` -> returns a list of strings.
*   `_tag_entry(name, overrides)` -> creates the object.

*   *Let's adjust the logic:*
    1.  Load `ADVERTISE_MODELS`.
    2.  Load `MODEL_DETAILS` (mapping model name -> dict).
    3.  If `ADVERTISE_MODELS` exists, we are in "Full Mimicry" mode. All advertised models are returned in `/api/tags`.
    4.  If no `AD리가_MODELS`, we list `loaded` models from `llama-server`.

*   *Wait, the user wants the running model's metadata too.*
*   In `/api/ps`, the models are the ones running.
*   In `/api/tags`, the models are the ones we want the client to see.

*   **Scenario A: User provides `LLAMA_ADVERTISE_MODELS="llama3:8b"` and `LLAMA_MODEL_DETAILS='{"llama3:8b": {"size": 5000000000, "digest": "abc", "family": "llama", "parameter_size": "8B"}}'`**
    *   `/api/tags` should return `llama3:8b` with those specific size/digest values.
    *   `/api/ps` should return it too.

*   *Refined `_tag_entry`:*
    ```python
    def _tag_entry(name: str, overrides: Dict[str, Any]) -> Dict[str, Any]:
        # overrides is the dict from LLAMA_MODEL_DETAILS for this specific model
        # if no overrides, we use defaults
        o = overrides or {}
        return {
            "name": name,
            "model": name,
            "modified_at": _iso_utc_now(),
            "size": o.get("size", 0),
            "digest": o.get("digest", f"sha256:{name}"),
            "details": {
                "format": "gguf",
                "family": o.get("family", name.split('/')[-1].split(':')[0]),
                "families": o.get("families", []),
                "parameter_size": o.get("parameter_size", "unknown"),
                "quantization_level": o.get("quantization_level", "unknown"),
                "parent_model": o.get("parent_model", ""),
            }
        }
    ```

*   `_load_model_details`: Keep as is, but ensure it's called once.
*   `_advertise_list`: Keep as is.
*   `_tag_entry`: Needs to be robust.
*   `_api/tags`:
    - If `advertised` exists: return `[_tag_entry(m, overrides.get(m, {})) for m in advertised]`.
    - Else: `loaded = await _upstream_loaded_models()`, return `[_tag_entry(m, overrides.get(m, {})) for m in loaded]`.

*   The current `_load_model_details` is called every request. Let's move it to a global load or cache it to avoid unnecessary IO.

*   `LLAMA_SERVER_URL` -> `http://localhost:8080`
*   `LLAMA_ADVERTISE_MODELS` -> `llama3,qwen:4b`
*   `LLAMA_MODEL_DETAILS` -> `{"llama3": {"size": 4800, "digest": "123", "family": "llama"}}`

*   *Request `/api/tags`:*
    Returns `llama3` and `qwen:4b`.
    For `llama3`, it pulls from `LLAMA_MODEL_DETAILS`.
    For `qwen:4b`, it uses defaults.

*   *Request `/api/ps`:*
    Returns the running models from llama-server.

*   *Request `/api/show?name=llama3`:*
    Returns details from `LLAMA_MODEL_DETAILS`.

*   The logic needs to be very clear about the "Source of Truth".
*   The "Source of Truth" for metadata is the `overrides` dict.

*   *Refactoring the logic for clarity:*
    1.  Load `ADVERTISE_MODELS` and `MODEL_DETAILS` at startup.
    2.  `/api/tags`:
        - If `ADVERTISE_MODELS` is not empty: return those models using `_tag_entry(name, overrides.get(name, {}))`.
        - If `ADVERTISE_MODELS` is empty: get `loaded` from `llama-server` and return `_tag_entry(name, overrides.get(name, {}))`.
    3.  `/api/ps`:
        - Get `loaded` from `llama-server`.
        - Return `_tag_entry(name, overrides.get(name, {}))` for each.
    4.  `/api/show`:
        - Match name to `ADVERTISE_MODELS` or `loaded`.
        - Return `_tag_entry`.

*   *One detail:* In `_tag_entry`, `families` should be a list. If we don't have it, it should be `[family]`.

*   *The user's specific request:* "returning running model's meta data in ollama model list meta data format".
*   This means the `details` object is crucial.
*   `_tag_entry` should look like this:
```python
def _tag_entry(name: str, overrides: Dict[str, Any]) -> Dict[str: Any]:
    family = overrides.get("family") or name.split("/")[-1].split(":")[0]
    return {
        "name": name,
        "model": name,
        "modified_at": _iso_utc_now(),
        "size": overrides.get("size", 0),
        "digest": overrides.get("digest", f"sha256:{name}"),
        "details": {
            "format": "gguf",
            "family": family,
            "families": overrides.get("families", [family]),
            "parameter_size": overrides.get("parameter_size", "unknown"),
            "quantization_level": overrides.get("quantization_level", "unknown"),
            "parent_model": overrides.get("parent_model", ""),
        }
    }
```

*   Wait, `_tag_entry` should not use `overrides.get("families", [family])` because if `families` is empty, we might want an empty list. Let's refine:
```python
def _tag_entry(name: str, overrides: Dict[str, Any]) -> Dict[str, Any]:
    # Fallback family to name
    family = overrides.get("family") or name.split("/")[- last_part_logic ].split(":")[0]
    # ...
    "families": overrides.get("families", [family] if family else []),
```

*   Make sure `LLAMA_MODEL_DETAILS` is a single dict.
*   Ensure `_tag_entry` handles empty overrides correctly.

*   *Self-Correction during coding:*
    If someone uses `/api/ps`, they expect the models actually running. If we only return `ADVERTISE_MODELS`, it might look like we have models that aren't running. But the goal is to make the client think they are there.
    However, `/api/ps` is specifically the *running* models. So `/api/ps` should *only* return the models fetched from `llama-server`.

*   *Revised Strategy for `_tag_entry`:*
    Let's split `_tag_entry` into two parts: one for the base info (name, size, digest) and one for the `details` block.
    Actually, a single function is fine if we pass the `overrides` correctly.

*   *One detail:* `size` and `digest` are important for `api/tags`.
*   If the user provides `LLAMA_MODEL_DETAILS`, they might provide a size in bytes.

*   Let's look at `_tag_entry` again.
    If name="llama3:8b" and overrides={"size": 5000}.
    It returns name="llama3:8b", size=5000.
    This is correct.

*   *Finalizing `_tag_entry`:*
    ```python
    def _tag_entry(name:g, overrides:Dict) -> Dict:
        family = overrides.get("family") or name.split("/")[-1].split(":")[0]
        return {
            "name": name,
            "model": name,
            "modified_at": _iso_utc_now(),
            "size": overrides.get("size", 0),
            "digest": overrides.get("digest", f"sha256:{name}"),
            "details": {
                "format": "gguf",
                "family": family,
                "families": overrides.get("families", [family] if family else []),
                "parameter_size": overrides.get("parameter_size", "unknown"),
                "quantization_level": overrides.get("quantization_level", "unknown"),
                "parent_model": overrides.get("parent_model", ""),
            }
        }
    ```

*   *The `_ollama_options_to_openai` function:*
    It handles `num_predict` -> `max_tokens`. This is good.

*   *The `_parse_sse_line` function:*
    Standard OpenAI SSE parsing.

lets write the code.

*   `LLAMA_ADVERTISE_MODELS` -> Used in `/api/tags`.
*   `LLAMA_MODEL_DETAILS` -> Used for all models to provide the "Ollama" metadata structure.
*   `/api/tags`: Returns `ADVERTISE_MODELS` (if exists) OR `loaded_models`.
*   `/api/ps`: Returns `loaded_models` (always).
*   `/api/show`: Returns metadata for the specific requested model.

This way, if a user wants to "fake" a model list, they use `ADVERTISE_MODELS`. If they want to just show what's running with specific metadata, they use `LLAMA_MODEL_DETAILS` and the `ADVERTISE_MODELS` will be empty.

*One more check on `_tag_entry`:*
If `name` is "llama3:8b", `name.split("/")[-1].split(":")[0]` -> `llama3`. Correct.

*What if `name` is `qwen2.5:7b`?*
`name.split("/")[-1]` -> `qwen2.5:7b`
`.split(":")[0]` -> `qswen2.5`
Correct.

*What if the user wants `size` to be 0?*
The `overrides.get("size", 0)` handles it.

*   The prompt: "returning running model's meta data in ollama model list meta data format".
*   The solution provides the `details` object which is exactly what the Ollama API returns in its `tags` list.

*   Use a singleton-style loading for `overrides`.
*   Ensure `_tag_entry` is the single source of truth for the JSON structure.

*(Self-Correction)*: In `/api/show`, if the model is not in `advertised`, the current logic might return 404. We should make sure `show` works for `loaded` models too.

*Refined `_tag_entry` call in `show`:*
If name is requested:
1. Try to find it in `overrides` (if it's an advertised model).
2. If not found, it's a running model.

Wait, `_load_model_details` returns a dict where keys are model names.
So `overrides.get(name, {})` is perfect.

*Let's finalize the structure.*

*   `_load_model_details` -> returns a dict `{ "model_name": { "size": 123, "family": "..." } }`.
is there any conflict?
If `LLAMA_ADVERTISE_MODELS="llama3"`, and `LLAMA_MODEL_DETAILS={"llama3": {...}}`.
`_tag_entry("llama3", {"size": 100})` -> `size` is 100.
Wait, the `overrides` passed to `_tag_entry` should be the specific object for that model.

*Let's check the `_tag_entry` usage:*
`_tag_entry(name, overrides.get(name, {}))` where `overrides` is the full dict from `LLAMA_MODEL_DETAILS`.
Yes, this is correct.

*   `/api/tags`: If `advertised` list is empty -> use `loaded`. If `advertised` is not empty -> use `advertised`.
*   `/api/ps`: Always `loaded`.
*   `/api/show`:
    If `name` in `advertised` or `name` in `loaded`:
    Return `_tag_entry(name, overrides.get(name, {}))`.

This seems logically consistent.

*   `LLAMA_ADVERTISE_MODELS`: `qwen:4b,llama3:8b`
*   `LLAMA_MODEL_DETAILS`: `{"qwen:4b": {"size": 3000, "family": "qwen", "parameter_size": "4B"}}`
*   `_tag_entry("qwen:4b", {"size": 3000, "family": "qwen", "parameter_size": "4B"})`
*   `name`="qwen:4b", `overrides`={"size": 3000, "family": "qwen", "parameter_size": "4B"}.
*   `family` = "qwen" (from overrides).
*   `details` -> `family`: "qwen", `parameter_size`: "4B".
*   `size`: 3000.
*   This matches the structure perfectly.

*One catch:* `_tag_entry` in `_api/ps` might need `size: 0` because the `loaded` models might not have a `size` defined in `LLAMA_MODEL_s_details` (since they might not be in the list).
Wait, if a model is running but *not* in `LLAMA_MODEL_DETAILS`, `overrides.get(name, {})` will be an empty dict.
`_tag_entry` will then use `0` for size and the name-derived family. This is exactly what we want!

The `_tag_entry` logic:
`size = overrides.get("size", 0)`
If the model is in `LLAMA_MODEL_DETAILS`, we get the size from there.
If it is just a running model not in the dict, size is 0. Perfect.

*   `_parse_sse_line` uses `line[5:]`. If `line` is `data: {"json":...}`, `line[5:]` is ` {"json":...}`.
*   `strip()` is used.
*   `[DONE]` is handled.
*   This is solid.

*   `_ollama_options_to_openai`:
    `num_predict` is converted to `max_tokens`. Correct.

*   `_generate_messages`:
    If `messages` is provided, use it. Else `[{"role": "user", "content": prompt}]`. This is the standard way to handle `generate` vs `chat` in Ollama-to-OpenAI translation.

*   `_stream_chat` and `_stream_generate`:
    They both use the same logic, just different output keys (`message` vs `response`).
    Wait, `/api/chat` returns `message: {content: ...}`.
    `/api/generate` returns `response: ...`.
    This is how Ollama works.

*   *Wait!* One small detail:
    In `_stream_chat`, `yield json.dumps(...) + "\n"`.
    In `_non_stream_chat`, it returns a dict.
    The `chat` endpoint: `return StreamingResponse(...)` or `return JSONResponse(...)`.
    This is correct.

*   *One more fix:* `_tag_entry` `name.split("/")[-1].split(":")[0]`.
    If name is `llama3:8b`, split("/") -> `['llama3:8b']`. Last -> `llama3:8b`. Split(":") -> `['llama3', '8b']`. First -> `llama3`. Correct.
    If name is `ns/model:tag`, split("/") -> `['ns', 'model:tag']`. Last -> `model:tag`. Split(":") -> `['model', 'tag']`. First -> `model`. Correct.

*   *Wait, the `_tag_entry` needs to be very careful with `families`.*
    If `overrides` has `families: ["llama", "gpt"]`, we use that.
    If it doesn't, we use `[family]`.
    This is the correct fallback.

*   *Final Polish:*
    Ensure `LLAMA_MODEL_s_details` is loaded once.
    In `_tag_entry`, ensure `family` doesn't get overwritten if `overrides` has it.

```python
def _tag_entry(name: str, overrides: Dict[str, Any]) -> Dict[str, Any]:
    # 1. Determine the base family from the name (e.g., "llama3:8b" -> "llama3")
    # We split by / to get the filename, then by : to get the model architecture name.
    name_part = name.split("/")[-1].split(":")[0]
    
    # 2. The user-provided family in overrides takes precedence.
    family = overrides.get("family") or name_part
    
    # 3. Build the standard Ollama-style metadata
    return {
        "name": name,
        "model": name,
        "modified_at": _iso_utc_now(),
        "size": overrides.get("size", 0),
        "digest": overrides.get("digest", f"sha256:{name}"),
        "details": {
            "format": "gguf",
            "family": family,
            "families": overrides.get("families", [family] if family else []),
            "parameter_size": overrides.get("parameter_size", "unknown"),
            "quantization_level": overrides.get("quantization_level", "unknown"),
            "parent_model": overrides.get("parent_model", ""),
        }
    }
```

Wait, `_tag_entry` is called with `overrides.get(name, {})`.
If we call `_tag_entry("llama3:8b", {"size": 500})`, the `name` is `llama3:8b`.
The `name_part` is `llama3`.
`family` becomes `llama3`.
This is perfect.

The user might have `LLAMA_ADVERTISE_MODELS="llama3:8b"` and `LLAMA_MODEL_s_details={"llama3:8b": {"family": "llama"}}`.
The logic holds.

*Final check on the `_api/show` endpoint:*
The `show` endpoint should return the model info. It currently returns `details: _model_details_for(name, overrides)`.
Since `_tag_entry` and `_model_details_for` share the logic, let's consolidate them or make `_model_details_for` return the same structure.

Let's make a helper `_get_model_details(name, overrides)` that returns the `details` dict.

```python
def _get_model_details(name: str, overrides: Dict[str, Any]) -> Dict[str, Any]:
    name_part = name.split("/")[-1].split(":")[0]
    family = overrides.get("family") or name_part
    return {
        "format": "gguf",
        "family": family,
        "families": overrides.get("families", [family] if family else []),
        "parameter_size": overrides.get("parameter_size", "unknown"),
        "quantization_level": overrides.get("quantization_level", "unknown"),
        "parent_model": overrides.get("parent_model", ""),
    }

def _tag_entry(name: str, overrides: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "name": name,
        "model": name,
        "modified_at": _iso_utc_now(),
        "size": overrides.get("size", 0),
        "digest": overrides.get("digest", f"sha256:{name}"),
        "details": _get_model_details(name, overrides),
    }
```
This is clean.

*   `/api/tags` -> `{"models": [...]}`
*   `/api/ps` -> `{"models": [...]}`
*   `/api/show` -> `{"modelfile": ..., "parameters": ..., "template": ..., "details": ..., "model_info": ...}`
*   `/api/chat` -> `{"model": ..., "message": ..., "done": ..., ...}`
*   `/api/generate` -> `{"model": ..., "response": ..., "done": ..., ...}`

*Wait, in `_non_stream_generate`, the key is `response` (the content).*
*In `_non_stream_chat`, the key is `message: {content: ...}`.*
This is consistent with how Ollama handles `generate` (text) vs `chat` (message object).

*One check on `_non_stream_chat` size/
