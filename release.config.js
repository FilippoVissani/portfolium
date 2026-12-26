const config = require('semantic-release-preconfigured-conventional-commits')
const releaseBranches = ["main"]
config.branches = releaseBranches
config.plugins.push(
    ["@semantic-release/github", {
        "assets": [
            { "path": "dist/portfolium-source.zip" },
            { "path": "dist/portfolium-windows.exe", "label": "Windows Executable" },
            { "path": "dist/portfolium-macos.dmg", "label": "macOS Application" },
            { "path": "dist/portfolium-linux", "label": "Linux Executable" },
            { "path": "dist/portfolium-cli-windows.exe", "label": "Windows Console Import CLI" },
            { "path": "dist/portfolium-cli-macos", "label": "macOS Console Import CLI" },
            { "path": "dist/portfolium-cli-linux", "label": "Linux Console Import CLI" }
        ]
    }],
    ["@semantic-release/git", {
        "assets": ["CHANGELOG.md", "package.json"],
        "message": "chore(release)!: [skip ci] ${nextRelease.version} released"
    }],
)
module.exports = config