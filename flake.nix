{
  description = "rox catalogue - the static catalogue rox installs workspaces, renderers, plugins and objects from";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";
    # nixpkgs 26.11 dropped x86_64-darwin and refuses to evaluate for it.
    nixpkgs-x86_64-darwin.url = "github:NixOS/nixpkgs/nixpkgs-26.05-darwin";
  };

  outputs =
    {
      self,
      nixpkgs,
      nixpkgs-x86_64-darwin,
    }:
    let
      systems = [
        "x86_64-linux"
        "aarch64-linux"
        "x86_64-darwin"
        "aarch64-darwin"
      ];
      pkgsFor =
        system:
        (if system == "x86_64-darwin" then nixpkgs-x86_64-darwin else nixpkgs).legacyPackages.${system};
    in
    {
      # The build is Python's standard library alone; rox comes from its
      # own checkout, passed with --rox.
      devShells = nixpkgs.lib.genAttrs systems (
        system:
        let
          pkgs = pkgsFor system;
        in
        {
          default = pkgs.mkShell {
            packages = [ pkgs.python3 ];

            # mkShell pins this to 1980 for reproducible builds, and the
            # build reads it as the publish date.
            shellHook = ''
              unset SOURCE_DATE_EPOCH
            '';
          };
        }
      );
    };
}
