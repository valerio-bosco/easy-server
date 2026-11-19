# Strumenti per easy-server: entra con `nix-shell`
{ pkgs ? import <nixpkgs> { } }:

pkgs.mkShell {
  packages = with pkgs; [
    android-tools # adb, fastboot
    pmbootstrap   # build e installazione di Nura (ex postmarketOS)
    dtc           # compilare/leggere devicetree
    git
    openssh
  ];
}
