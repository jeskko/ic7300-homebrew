// Adds functions that are only reached by a tail call and takes them out of the function that had swallowed them.
// Arguments: file with one address per line (hex, ARM), result file for the decompiled C of new and changed functions (or -).
//@category ICOM.ARM-Thumb
import ghidra.app.script.GhidraScript;
import ghidra.app.decompiler.*;
import ghidra.app.cmd.disassemble.*;
import ghidra.app.cmd.function.*;
import ghidra.program.model.address.*;
import ghidra.program.model.listing.*;
import java.io.*; import java.nio.file.*; import java.util.*;
public class AddTailCalled extends GhidraScript {
  public void run() throws Exception {
    Listing L=currentProgram.getListing(); FunctionManager F=currentProgram.getFunctionManager();
    int n0=F.getFunctionCount(), made=0, was=0, split=0, fail=0; Set<Function> out=new LinkedHashSet<>(), fix=new LinkedHashSet<>();
    for(String l:Files.readAllLines(Paths.get(getScriptArgs()[0]))){ if(l.isBlank()) continue; Address a=toAddr(Long.parseLong(l.trim(),16));
      if(F.getFunctionAt(a)!=null){ was++; continue; }
      if(L.getInstructionAt(a)==null) new ArmDisassembleCommand(a,null,false).applyTo(currentProgram);
      if(L.getInstructionAt(a)==null){ println("NOCODE "+a); fail++; continue; }
      Function in=F.getFunctionContaining(a);
      if(in!=null){ AddressSet body=new AddressSet(in.getBody()); long b0=body.getNumAddresses();
        AddressSetView own=CreateFunctionCmd.getFunctionBody(monitor,currentProgram,a); body.delete(own); 
        if(body.contains(in.getEntryPoint())){ in.setBody(body); split++; fix.add(in); println("SPLIT "+in.getName()+" "+b0+" -> "+body.getNumAddresses()+" for "+a); } else { println("OVERLAP "+a+" in "+in.getName()); fail++; continue; } }
      if(new CreateFunctionCmd(a).applyTo(currentProgram)&&F.getFunctionAt(a)!=null){ made++; out.add(F.getFunctionAt(a)); } else { fail++; println("NOFN "+a); } }
    for(Function f:fix){ long b=f.getBody().getNumAddresses(); CreateFunctionCmd.fixupFunctionBody(currentProgram,f,monitor); if(b!=f.getBody().getNumAddresses()) println("REFIT "+f.getName()+" "+b+" -> "+f.getBody().getNumAddresses()); }
    println("FUNCS "+n0+" -> "+F.getFunctionCount()+" made "+made+" already "+was+" split "+split+" failed "+fail);
    if(getScriptArgs().length>1&&!getScriptArgs()[1].equals("-")){ out.addAll(fix); DecompInterface di=new DecompInterface(); di.openProgram(currentProgram); int bad=0;
      try(PrintWriter w=new PrintWriter(getScriptArgs()[1])){ for(Function f:out){ DecompileResults r=di.decompileFunction(f,30,monitor); String s=r.getDecompiledFunction()==null?null:r.getDecompiledFunction().getC();
        if(s==null||s.contains("halt_baddata")){ println("BAD "+f.getEntryPoint()); bad++; } if(s!=null) w.println("//@ "+f.getEntryPoint()+"\n"+s); } }
      println("DECOMPILED "+out.size()+" bad "+bad); }
  }
}
