import unittest

from llamalink import clients, commands, netinfo, releases, signing, sysinfo

# File names of the real llama.cpp release b13468 (2026-12-18).
T = "b13468"
REAL = """cudart-llama-b13468-bin-ubuntu-cuda-12.8-x64.tar.gz
cudart-llama-b13468-bin-ubuntu-cuda-13.5-arm64.tar.gz
cudart-llama-b13468-bin-ubuntu-cuda-13.5-x64.tar.gz
cudart-llama-bin-win-cuda-12.4-x64.zip
cudart-llama-bin-win-cuda-13.5-arm64.zip
cudart-llama-bin-win-cuda-13.5-x64.zip
llama-b13468-bin-macos-arm64.tar.gz
llama-b13468-bin-ubuntu-arm64.tar.gz
llama-b13468-bin-ubuntu-cuda-12.8-x64.tar.gz
llama-b13468-bin-ubuntu-cuda-13.5-arm64.tar.gz
llama-b13468-bin-ubuntu-cuda-13.5-x64.tar.gz
llama-b13468-bin-ubuntu-vulkan-arm64.tar.gz
llama-b13468-bin-ubuntu-vulkan-x64.tar.gz
llama-b13468-bin-ubuntu-x64.tar.gz
llama-b13468-bin-win-cpu-arm64.zip
llama-b13468-bin-win-cpu-x64.zip
llama-b13468-bin-win-cuda-12.4-x64.zip
llama-b13468-bin-win-cuda-13.5-arm64.zip
llama-b13468-bin-win-cuda-13.5-x64.zip
llama-b13468-bin-win-vulkan-arm64.zip
llama-b13468-bin-win-vulkan-x64.zip
llama-b13468-ui.tar.gz""".split()


def pc(os="windows", arch="x64", vendor="none", driver=""):
    return {"os": os, "arch": arch, "gpu_vendor": vendor, "nvidia_driver": driver}


class Net(unittest.TestCase):
    def test_private(self):
        for ip in ["192.168.1.5", "10.0.0.2", "172.16.4.4", "169.254.12.9", "127.0.0.1", "fe80::1"]:
            self.assertTrue(netinfo.is_private(ip), ip)
        for ip in ["8.8.8.8", "172.32.0.1", "2607:f8b0::1", "", "nonsense"]:
            self.assertFalse(netinfo.is_private(ip), ip)

    def test_broadcast_targets(self):
        self.assertEqual(
            netinfo.broadcast_targets("192.168.1.20"), ["255.255.255.255", "192.168.1.255"]
        )
        self.assertEqual(
            netinfo.broadcast_targets("169.254.7.7"), ["255.255.255.255", "169.254.255.255"]
        )


class Signing(unittest.TestCase):
    def setUp(self):
        self.key = signing.derive_key("abcd-2345", "node1")
        self.now = 1_000_000.0
        self.v = signing.Verifier(self.key, now=lambda: self.now)

    def _args(self, body=b"{}", ts=None, nonce="n1", key=None):
        ts = int(self.now if ts is None else ts)
        bh = signing.body_hash(body)
        return bh, ts, nonce, signing.sign(key or self.key, "POST", "/peer/x", bh, ts, nonce)

    def test_code_is_forgiving(self):
        self.assertEqual(self.key, signing.derive_key("ABCD2345", "node1"))
        self.assertNotEqual(self.key, signing.derive_key("ABCD2345", "node2"))

    def test_good(self):
        bh, ts, n, sig = self._args()
        self.assertEqual(self.v.check("POST", "/peer/x", bh, ts, n, sig), (True, "ok"))

    def test_tampered_body(self):
        _, ts, n, sig = self._args()
        ok, _ = self.v.check("POST", "/peer/x", signing.body_hash(b'{"a":1}'), ts, n, sig)
        self.assertFalse(ok)

    def test_other_path(self):
        bh, ts, n, sig = self._args()
        self.assertFalse(self.v.check("POST", "/peer/y", bh, ts, n, sig)[0])

    def test_wrong_key(self):
        bh, ts, n, sig = self._args(key=signing.derive_key("ZZZZ9999", "node1"))
        self.assertEqual(self.v.check("POST", "/peer/x", bh, ts, n, sig), (False, "bad signature"))

    def test_replay(self):
        bh, ts, n, sig = self._args()
        self.assertTrue(self.v.check("POST", "/peer/x", bh, ts, n, sig)[0])
        self.assertEqual(self.v.check("POST", "/peer/x", bh, ts, n, sig), (False, "replayed"))

    def test_skew(self):
        bh, ts, n, sig = self._args(ts=self.now - 601)
        self.assertEqual(
            self.v.check("POST", "/peer/x", bh, ts, n, sig), (False, "clock too far off")
        )
        bh, ts, n, sig = self._args(ts=self.now - 599, nonce="n2")
        self.assertTrue(self.v.check("POST", "/peer/x", bh, ts, n, sig)[0])

    def test_missing(self):
        self.assertFalse(self.v.check("GET", "/peer/x", "x", None, None, None)[0])


class Picking(unittest.TestCase):
    def pick(self, info, backend="auto"):
        return releases.pick_assets(REAL, T, info, backend)

    def test_windows_nvidia_new_driver(self):
        self.assertEqual(
            self.pick(pc(vendor="nvidia", driver="617.71")),
            ["llama-b13468-bin-win-cuda-13.5-x64.zip", "cudart-llama-bin-win-cuda-13.5-x64.zip"],
        )

    def test_windows_nvidia_older_driver(self):
        self.assertEqual(
            self.pick(pc(vendor="nvidia", driver="560.94")),
            ["llama-b13468-bin-win-cuda-12.4-x64.zip", "cudart-llama-bin-win-cuda-12.4-x64.zip"],
        )

    def test_windows_nvidia_ancient_driver_falls_back(self):
        self.assertEqual(
            self.pick(pc(vendor="nvidia", driver="471.11")),
            ["llama-b13468-bin-win-vulkan-x64.zip"],
        )

    def test_windows_other(self):
        self.assertEqual(self.pick(pc()), ["llama-b13468-bin-win-cpu-x64.zip"])
        self.assertEqual(self.pick(pc(vendor="amd")), ["llama-b13468-bin-win-vulkan-x64.zip"])
        self.assertEqual(
            self.pick(pc(vendor="nvidia", driver="617.71"), "cpu"),
            ["llama-b13468-bin-win-cpu-x64.zip"],
        )

    def test_linux(self):
        self.assertEqual(
            self.pick(pc("linux", vendor="nvidia", driver="590.44")),
            [
                "llama-b13468-bin-ubuntu-cuda-13.5-x64.tar.gz",
                "cudart-llama-b13468-bin-ubuntu-cuda-13.5-x64.tar.gz",
            ],
        )
        self.assertEqual(
            self.pick(pc("linux", vendor="nvidia", driver="575.10")),
            [
                "llama-b13468-bin-ubuntu-cuda-12.8-x64.tar.gz",
                "cudart-llama-b13468-bin-ubuntu-cuda-12.8-x64.tar.gz",
            ],
        )
        self.assertEqual(self.pick(pc("linux")), ["llama-b13468-bin-ubuntu-x64.tar.gz"])
        self.assertEqual(
            self.pick(pc("linux", vendor="intel")), ["llama-b13468-bin-ubuntu-vulkan-x64.tar.gz"]
        )

    def test_mac(self):
        self.assertEqual(
            self.pick(pc("macos", "arm64", "apple")), ["llama-b13468-bin-macos-arm64.tar.gz"]
        )
        with self.assertRaises(releases.NoBuild):
            self.pick(pc("macos", "x64"))

    def test_half_uploaded_release_is_skipped(self):
        rels = [
            {"tag": "b13469", "assets": [{"name": "llama-b13469-ui.tar.gz", "size": 1}]},
            {"tag": T, "assets": [{"name": n, "size": 1} for n in REAL]},
        ]
        self.assertEqual(releases.choose_release(rels, pc())["tag"], T)
        with self.assertRaises(releases.NoBuild):
            releases.choose_release(rels, pc(), pinned="b13469")

    def test_asset_url_is_strict(self):
        self.assertTrue(releases.asset_url(T, REAL[0]).startswith(releases.DOWNLOAD_PREFIX))
        for tag, name in [("../x", "a.zip"), (T, "../a.zip"), (T, "a/b.zip"), ("latest", "a.zip")]:
            with self.assertRaises(ValueError):
                releases.asset_url(tag, name)


class Commands(unittest.TestCase):
    def test_worker(self):
        self.assertEqual(
            commands.worker_argv("w", "169.254.1.2", 50052),
            ["w", "-H", "169.254.1.2", "-p", "50052", "-c"],
        )

    def test_server_local(self):
        argv = commands.server_argv("s", {"path": "m.gguf"}, ["a:1", "b:2"], 8080, api_key="k")
        self.assertEqual(
            argv,
            ["s", "-m", "m.gguf", "--rpc", "a:1,b:2", "--host", "127.0.0.1", "--port", "8080"],
        )
        # Forcing all layers onto GPUs stops llama.cpp fitting a model to free memory.
        self.assertNotIn("-ngl", argv)

    def test_server_shared(self):
        argv = commands.server_argv(
            "s", {"hf": "unsloth/x-GGUF:Q4_K_M"}, [], 8080, share=True, api_key="k",
            settings={"ctx": 8192, "extra": "--threads 8"},
        )
        self.assertEqual(argv[1:3], ["-hf", "unsloth/x-GGUF:Q4_K_M"])
        self.assertNotIn("--rpc", argv)
        self.assertEqual(argv[argv.index("--host") + 1], "0.0.0.0")
        self.assertEqual(argv[argv.index("--api-key") + 1], "k")
        self.assertEqual(argv[argv.index("-c") + 1], "8192")
        self.assertEqual(argv[-2:], ["--threads", "8"])

    def test_settings_become_options(self):
        argv = commands.settings_argv({
            "ctx": "65536", "parallel": 2, "kv": "q8_0", "gpu_layers": "ALL", "reserve_mb": 2048,
            "reasoning": "off", "max_tokens": 4096, "temp": "0.7", "top_p": 0.9, "top_k": "40",
            "repeat_penalty": "1.1",
        })
        self.assertEqual(argv, [
            "-c", "65536", "-np", "2", "-ctk", "q8_0", "-ctv", "q8_0", "-ngl", "all",
            "-fitt", "2048", "-rea", "off", "-n", "4096", "--temp", "0.7", "--top-p", "0.9",
            "--top-k", "40", "--repeat-penalty", "1.1",
        ])

    def test_speed_options(self):
        self.assertEqual(
            commands.settings_argv({"spec": "draft-mtp", "spec_n": 2, "flash": "on"}),
            ["-fa", "on", "--spec-type", "draft-mtp", "--spec-draft-n-max", "2"],
        )
        self.assertEqual(commands.settings_argv({"spec": "ngram-mod", "spec_n": 2}),
                         ["--spec-type", "ngram-mod"])
        self.assertEqual(commands.settings_argv({"spec": "draft-eagle9", "spec_n": 2}), [])

    def test_performance_options(self):
        self.assertEqual(
            commands.settings_argv({"threads": 16, "batch": 4096, "ubatch": 1024, "cpu_moe": "all",
                                    "moe_cache_mb": 2048, "load_mode": "mmap+mlock",
                                    "tensor_split": "3, 1,1"}),
            ["-t", "16", "-b", "4096", "-ub", "1024", "-cmoe", "--moe-cache-mib", "2048",
             "-lm", "mmap+mlock", "-ts", "3,1,1"],
        )
        self.assertEqual(commands.settings_argv({"cpu_moe": "12"}), ["-ncmoe", "12"])
        self.assertEqual(
            commands.settings_argv({"cpu_moe": "some", "load_mode": "fast", "tensor_split": "3;1"}), [])

    def test_drafter_file(self):
        self.assertEqual(
            commands.settings_argv({"spec": "draft-dspark", "spec_n": 3,
                                    "spec_model": '"D:\\m\\dspark-Q8_0.gguf"'}),
            ["--spec-type", "draft-dspark", "-md", "D:\\m\\dspark-Q8_0.gguf", "--spec-draft-n-max", "3"],
        )
        # a drafter file means nothing for the n-gram kind
        self.assertEqual(commands.settings_argv({"spec": "ngram-mod", "spec_model": "x.gguf"}),
                         ["--spec-type", "ngram-mod"])

    def test_default_settings_add_nothing(self):
        self.assertEqual(commands.settings_argv({}), [])
        self.assertEqual(commands.settings_argv(None), [])
        self.assertEqual(commands.settings_argv(commands.DEFAULT_SETTINGS), [])

    def test_bad_settings_fall_back_to_defaults(self):
        argv = commands.settings_argv({
            "ctx": "lots", "parallel": -3, "kv": "q2; rm -rf", "gpu_layers": "most",
            "reasoning": "maybe", "temp": "hot", "top_p": 7, "reserve_mb": None,
        })
        self.assertEqual(argv, [])
        self.assertEqual(commands.clean_settings({"temp": "0"})["temp"], "0")
        self.assertEqual(commands.settings_argv({"temp": "0"}), ["--temp", "0"])

    def test_server_needs_model(self):
        with self.assertRaises(ValueError):
            commands.server_argv("s", {}, [], 8080)


class Memory(unittest.TestCase):
    def test_verdicts(self):
        from llamalink import models

        gb = 1e9 / (1 << 20)  # one decimal gigabyte in MiB
        # the real case: 335 GB model, about 144 GB of GPUs, 128 GB of memory
        verdict, text = models.memory_verdict(335 * gb, 144 * gb, 128 * gb)
        self.assertEqual(verdict, "no")
        self.assertIn("335 GB", text)
        self.assertIn("Trying anyway", text)
        self.assertEqual(models.memory_verdict(100 * gb, 48 * gb, 128 * gb)[0], "slow")
        self.assertEqual(models.memory_verdict(40 * gb, 48 * gb, 128 * gb)[0], "ok")
        # memory size unknown: never block on a guess
        self.assertEqual(models.memory_verdict(335 * gb, 144 * gb, 0)[0], "slow")

    def test_split_model_size(self):
        import tempfile
        from pathlib import Path
        from llamalink import models

        d = Path(tempfile.mkdtemp())
        for i, n in [(1, 4), (2, 6), (3, 5)]:
            (d / f"M-{i:05d}-of-00003.gguf").write_bytes(b"x" * n)
        self.assertEqual(models.file_size(str(d / "M-00001-of-00003.gguf")), 15)
        self.assertEqual(models.file_size(str(d / "missing.gguf")), 0)


class Misc(unittest.TestCase):
    def test_snippets_carry_address_and_key(self):
        for s in clients.snippets("http://10.0.0.5:8080/v1", "ll-abc"):
            self.assertIn("http://10.0.0.5:8080/v1", s["text"])
            self.assertIn("ll-abc", s["text"])

    def test_vendor_names(self):
        self.assertEqual(sysinfo.vendor_from_names(["AMD Radeon RX 7900 XT"]), "amd")
        self.assertEqual(sysinfo.vendor_from_names(["Intel(R) Arc(TM) A770"]), "intel")
        self.assertEqual(sysinfo.vendor_from_names(["Intel(R) UHD Graphics 770"]), "none")
        self.assertEqual(sysinfo.vendor_from_names(["NVIDIA GeForce RTX 5090"]), "nvidia")


if __name__ == "__main__":
    unittest.main()
