# Nix development shell for doSports WiFi Linux app
{ pkgs ? import <nixpkgs> {} }:

pkgs.mkShell {
  name = "dosports-wifi";

  packages = with pkgs; [
    (python3.withPackages (ps: with ps; [
      pyqt6
      pygame
    ]))
  ];

  shellHook = ''
    echo "doSports WiFi dev shell ready."
    echo "Run:  python3 main.py"
    echo "      python3 main.py --autostart"
    echo "      python3 main.py --check"
  '';
}
