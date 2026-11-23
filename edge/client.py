import argparse
import http.client
import json
import time
import urllib.error
import urllib.request

from . import recorder
from .config import Config, EdgeError


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise EdgeError("Server redirected request; refusing to forward credentials")


class Client:
    def __init__(self, config):
        self.config = config
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
        self.observation_context = {}

    def request(self, path, body=None, key=None, text=False):
        headers = {"Content-Type": "application/json"}
        auth = self.config.key if key is None else key
        if auth:
            headers["Authorization"] = "Bearer " + auth
        req = urllib.request.Request(
            self.config.base + path,
            data=json.dumps(body).encode() if body is not None else None,
            headers=headers,
        )
        try:
            with self.opener.open(req, timeout=self.config.timeout) as r:
                raw = r.read(4 * 1024 * 1024 + 1)
                if len(raw) > 4 * 1024 * 1024:
                    raise EdgeError("Server response exceeded 4 MiB")
                if text:
                    return raw.decode()
                data = json.loads(raw)
                if not isinstance(data, dict):
                    raise EdgeError("Malformed response: expected a JSON object")
                return data
        except urllib.error.HTTPError as e:
            error = EdgeError(
                f"HTTP {e.code}: check authentication (401), model (404/503), or server"
            )
            try:
                error.edge_receipt = recorder.sanitize(
                    json.loads(e.read(4 * 1024 * 1024)).get("edge_receipt")
                )
            except Exception:
                pass
            finally:
                e.close()
            raise error from None
        except TimeoutError:
            raise EdgeError("Request timed out; check server and reduce prompt/context") from None
        except urllib.error.URLError:
            raise EdgeError(
                "Cannot reach server; check address, USB forwarding or Wi-Fi/tailnet"
            ) from None
        except (ValueError, UnicodeError):
            raise EdgeError("Malformed response: invalid JSON or text") from None
        except (OSError, http.client.HTTPException):
            raise EdgeError("Network connection interrupted") from None

    def health(self):
        data = self.request("/health")
        if data.get("simulated") is True:
            self.observation_context = {
                "execution_mode": "SIMULATED",
                "mode_source": "mock_response",
            }
        if data.get("status") != "ok":
            raise EdgeError("Server not healthy or model still loading")
        return data

    def models(self):
        try:
            response = self.request("/v1/models")
            if response.get("simulated") is True:
                self.observation_context = {
                    "execution_mode": "SIMULATED",
                    "mode_source": "mock_response",
                }
            data = response["data"]
            if not data:
                raise KeyError
            names = [m["id"] for m in data]
            if not all(isinstance(n, str) and n for n in names):
                raise KeyError
            return names
        except (KeyError, TypeError):
            raise EdgeError("Model unavailable or malformed model list") from None

    def auth_check(self):
        """Protected inference endpoint, not public health/model discovery."""
        model = self.models()[0]
        body = {
            "model": model,
            "messages": [{"role": "user", "content": "Hi"}],
            "max_tokens": 1,
            "temperature": 0,
            "stream": False,
            "chat_template_kwargs": {"enable_thinking": False},
        }
        for key in ("", "invalid-" * 8):
            try:
                self.request("/v1/chat/completions", body, key=key)
            except EdgeError as e:
                if str(e).startswith("HTTP 401:"):
                    continue
                raise EdgeError("Auth check inconclusive; expected HTTP 401") from None
            raise EdgeError("AUTH FAILURE: inference accepted a missing/incorrect API key")
        self.chat("Hi", max_tokens=1, model=model)
        return {"auth": "verified", "missing_key": 401, "wrong_key": 401, "valid_key": 200}

    def chat(self, prompt, max_tokens=128, seed=42, model=None):
        observation = recorder.observe(self.observation_context)
        try:
            result = self._chat(prompt, max_tokens, seed, model)
            receipt = recorder.client_receipt(
                observation, result=result, context=self.observation_context
            )
            result.pop("edge_receipt", None)
            result["receipt"] = receipt
            return result
        except EdgeError as error:
            error.edge_receipt = recorder.client_receipt(
                observation, error=error, context=self.observation_context
            )
            raise

    def _chat(self, prompt, max_tokens=128, seed=42, model=None):
        started = time.perf_counter()
        result = self.request(
            "/v1/chat/completions",
            {
                "model": model or self.models()[0],
                "messages": [{"role": "user", "content": prompt}],
                "max_tokens": max_tokens,
                "seed": seed,
                "temperature": 0,
                "stream": False,
                "chat_template_kwargs": {"enable_thinking": False},
            },
        )
        try:
            answer = result["choices"][0]["message"]["content"]
            if not isinstance(answer, str):
                raise TypeError
        except (KeyError, IndexError, TypeError):
            raise EdgeError("Malformed response: missing assistant content") from None
        if not isinstance(result.get("usage", {}), dict) or not isinstance(
            result.get("timings", {}), dict
        ):
            raise EdgeError("Malformed response: usage and timings must be objects")
        return {
            "answer": answer,
            "model": result.get("model", model),
            "latency_s": time.perf_counter() - started,
            "usage": result.get("usage") or {},
            "timings": result.get("timings") or {},
            "simulated": bool(result.get("simulated", False)),
            "edge_receipt": result.get("edge_receipt"),
        }


def main():
    p = argparse.ArgumentParser(
        description="USB: adb forward tcp:8081 tcp:8081; Wi-Fi/tailnet: LLM_HOST"
    )
    p.add_argument("prompt", nargs="?")
    p.add_argument("--health", action="store_true")
    p.add_argument("--models", action="store_true")
    p.add_argument("--auth-check", action="store_true")
    args = p.parse_args()
    try:
        client = Client(Config.env())
        if args.health:
            output = client.health()
        elif args.models:
            output = client.models()
        elif args.auth_check:
            output = client.auth_check()
        elif args.prompt:
            output = client.chat(args.prompt)
        else:
            p.error("Provide a prompt, --health, --models or --auth-check")
        print(json.dumps(output, indent=2))
    except EdgeError as e:
        p.exit(1, f"error: {e}\n")


if __name__ == "__main__":
    main()
