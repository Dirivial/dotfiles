{
  description = "NixOS with Hyprland";

  inputs = {
    nixpkgs.url = "nixpkgs/nixos-26.05";
    nixpkgs-unstable.url = "nixpkgs/nixos-unstable";
    home-manager = {
      url = "github:nix-community/home-manager/release-26.05";
      inputs.nixpkgs.follows = "nixpkgs";
    };
    microvm = {
      url = "github:microvm-nix/microvm.nix";
      inputs.nixpkgs.follows = "nixpkgs";
    };
    whisper-dictation = {
      url = "github:jacopone/whisper-dictation";
      inputs.nixpkgs.follows = "nixpkgs";
    };
  };

  outputs = { self, nixpkgs, home-manager, ... } @ inputs: {
    packages.x86_64-linux.codex = nixpkgs.legacyPackages.x86_64-linux.callPackage ./packages/codex.nix { };

    nixosConfigurations = {
      laptop = nixpkgs.lib.nixosSystem {
        specialArgs = {
          inherit inputs;
          whisperCuda = false;
        };
        system = "x86_64-linux";
        modules = [
          ./hosts/common/configuration.nix
          ./hosts/laptop/configuration.nix
          home-manager.nixosModules.home-manager
          {
            home-manager = {
              useGlobalPkgs = true;
              useUserPackages = true;
              extraSpecialArgs = { inherit inputs; };
              users.alkade = {
                imports = [
                  ./hosts/common/home.nix
                  ./hosts/laptop/home.nix
                ];
              };
              backupFileExtension = "backup";
            };
          }
        ];
      };

      desktop = nixpkgs.lib.nixosSystem {
        specialArgs = {
          inherit inputs;
          whisperCuda = true;
        };
        system = "x86_64-linux";
        modules = [
          ./hosts/common/configuration.nix
          ./hosts/desktop/configuration.nix
          home-manager.nixosModules.home-manager
          {
            home-manager = {
              useGlobalPkgs = true;
              useUserPackages = true;
              extraSpecialArgs = { inherit inputs; };
              users.alkade = {
                imports = [
                  ./hosts/common/home.nix
                  ./hosts/desktop/home.nix
                ];
              };
              backupFileExtension = "backup";
            };
          }
        ];
      };
    };
  };
}
