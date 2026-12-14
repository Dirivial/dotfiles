{
  lib,
  stdenvNoCC,
  fetchurl,
  glibc,
  installShellFiles,
  jq,
  patchelf,
  versionCheckHook,
}:
stdenvNoCC.mkDerivation (finalAttrs: {
  pname = "codex";
  version = "0.177.4";

  src = fetchurl {
    url = "https://github.com/openai/codex/releases/download/rust-v${finalAttrs.version}/codex-package-x86_64-unknown-linux-musl.tar.gz";
    hash = "sha256-VyPFHHFTLtSxT4QqE3ixZi7IkxZGE/Y5qmGmvbEySOk=";
  };
  sourceRoot = ".";

  nativeBuildInputs = [
    installShellFiles
    jq
    patchelf
  ];
  dontBuild = true;
  # Preserve the release's binaries, library paths and recorded resource hashes.
  dontStrip = true;
  dontPatchELF = true;

  installPhase = ''
    runHook preInstall
    mkdir -p "$out"
    cp -a bin codex-package.json codex-path codex-resources "$out/"

    # The CLI and helpers are static; the bundled voice host uses glibc.
    voiceHost="$out/codex-resources/voice/bin/codex-voice-host"
    patchelf --set-interpreter "${glibc}/lib/ld-linux-x86-64.so.2" \
      --add-rpath "${lib.getLib glibc}/lib" "$voiceHost"
    voiceManifest="$out/codex-resources/voice/manifest.json"
    jq --arg hash "$(sha256sum "$voiceHost" | cut -d ' ' -f1)" \
      '.sha256["codex-resources/voice/bin/codex-voice-host"] = $hash' \
      "$voiceManifest" > "$voiceManifest.tmp"
    mv "$voiceManifest.tmp" "$voiceManifest"

    mkdir -p "$TMPDIR/codex-completions"
    installShellCompletion --cmd codex \
      --bash <(env CODEX_HOME="$TMPDIR/codex-completions" "$out/bin/codex" completion bash) \
      --fish <(env CODEX_HOME="$TMPDIR/codex-completions" "$out/bin/codex" completion fish) \
      --zsh <(env CODEX_HOME="$TMPDIR/codex-completions" "$out/bin/codex" completion zsh)
    runHook postInstall
  '';

  doInstallCheck = true;
  nativeInstallCheckInputs = [ versionCheckHook ];

  meta = {
    description = "Lightweight coding agent that runs in your terminal";
    homepage = "https://github.com/openai/codex";
    changelog = "https://github.com/openai/codex/releases/tag/rust-v${finalAttrs.version}";
    license = lib.licenses.asl20;
    mainProgram = "codex";
    platforms = [ "x86_64-linux" ];
    sourceProvenance = [ lib.sourceTypes.binaryNativeCode ];
  };
})
