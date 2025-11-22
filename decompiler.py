import subprocess
import os
import zipfile
class Decompiler:
    """Wrapper for decompilation tools."""
    def __init__(self, config):
        self.jar_path = config.get("TARGET_JAR")
        self.output_dir =  config.get("OUTPUT_DIR")
        self.tool = config.get("tool")
        self.config = config

    def run(self):
        if not os.path.exists(self.output_dir):
            os.makedirs(self.output_dir, exist_ok=True)
        if  os.listdir(self.output_dir):
            print(f"⚡ {self.output_dir} not empty, skipping decompilation.")
            return

        print(f"🔨 Decompiling {self.jar_path} using {self.tool}...")
        if self.tool == "fernflower":
            fernflower_path =  self.config.get("fernflower_path")
            print(fernflower_path,self.jar_path)
            subprocess.run(
                    ["java", "-jar", fernflower_path, self.jar_path,self.output_dir], 
                    check=True, 
                    #stdout=subprocess.DEVNULL
                )
        jar_filename = os.path.basename(self.jar_path)
        decompiled_jar = os.path.join(self.output_dir,jar_filename)

        if not os.path.exists(decompiled_jar):
            raise RuntimeError(f"Fernflower pretended to run but didn’t create {decompiled_jar}")
        
        with zipfile.ZipFile(decompiled_jar) as z:
            z.extractall(self.output_dir)
    
    def run_smali(self):
        output_dir = os.join(self.output_dir,"smali")
        if not os.path.exists(output_dir):
            os.makedirs(self.output_dir, exist_ok=True)
        d8_path = self.config["d8_path"]
        print(f"🔨 Decompiling {self.jar_path} using {d8_path}...")
        subprocess.run(
                    [d8_path,self.jar_path ,"--output ",output_dir ], 
                    check=True, 
                    #stdout=subprocess.DEVNULL
                )
        dex_file_path = os.path.join(self.output_dir,"classes.dex")
        if os.path.exists(dex_file_path):
            print("Successfully decompiled to dex file")
        else:
            raise RuntimeError(f"did not decompiled to dex")
        
        baksmali_path = self.config["baksmali_path"]

        print(f"🔨 Decompiling {dex_file_path} using {baksmali_path}...")

        subprocess.run(
                    ["java","-jar",baksmali_path,"d",dex_file_path,"-o",output_dir], 
                    check=True, 
                    #stdout=subprocess.DEVNULL
                )