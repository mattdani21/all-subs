class Allsubs < Formula
  desc "Retrieval-first AI subtitles for web video, with local engine and Chrome extension"
  homepage "https://github.com/mattdani21/all-subs"
  url "https://github.com/mattdani21/all-subs/releases/download/v0.5.0/AllSubs-0.5.0.zip"
  version "0.5.0"
  license "MIT"

  # Pin this to the SHA-256 of AllSubs-0.5.0.zip listed in the release's
  # SHA256SUMS.txt (also printed by `./allsubs package`) when v0.5.0 ships.
  # sha256 "REPLACE_WITH_SHA256_OF_AllSubs-0.5.0.zip"

  depends_on "ffmpeg"
  depends_on "yt-dlp"
  depends_on "whisper-cpp" => :recommended

  def install
    prefix_dir = Dir["AllSubs-*"].find { |entry| File.directory?(entry) } || "."
    %w[allsubs engine extension packaging test docs README.md LICENSE .env.example].each do |entry|
      path = File.join(prefix_dir, entry)
      libexec.install path if File.exist?(path)
    end
    chmod 0755, libexec/"allsubs"

    # Wrapper keeps ROOT pointing at libexec so engine/, extension/, test/ resolve.
    (bin/"allsubs").write <<~SH
      #!/bin/bash
      exec "#{libexec}/allsubs" "$@"
    SH
    chmod 0755, bin/"allsubs"
  end

  def caveats
    <<~EOS
      Start the local engine:
        allsubs start        # or: brew services start allsubs

      Verify end-to-end in under 10 seconds:
        allsubs demo

      Load the Chrome extension (chrome://extensions -> Developer mode -> Load unpacked):
        #{opt_libexec}/extension

      Pair the extension with the engine:
        allsubs token
    EOS
  end

  service do
    run [opt_bin/"allsubs", "start"]
    working_dir libexec
    keep_alive false
    log_path var/"log/allsubs.log"
    error_log_path var/"log/allsubs.log"
    environment_variables ALLSUBS_PORT: "8765",
                          PATH: "#{HOMEBREW_PREFIX}/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
  end

  test do
    require "json"

    ENV["HOME"] = testpath.to_s
    assert_match "usage:", shell_output("#{bin}/allsubs --help")

    token = shell_output("#{bin}/allsubs token").strip
    assert_match(/\A[0-9a-f]{48}\z/, token)
    token_path = testpath/".allsubs/auth.token"
    assert_equal token, token_path.read
    assert_equal "600", format("%o", token_path.stat.mode & 0o777)

    report = JSON.parse(shell_output("#{bin}/allsubs doctor --json"))
    assert_equal version.to_s, report.dig("extension", "version")
  end
end
