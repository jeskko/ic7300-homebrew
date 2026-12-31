// Adds functions Ghidra missed and turns ARM code stored as Thumb back into ARM.
// Arguments: folder with entries.txt ("address mode", mode 1 = Thumb) and modes.txt ("start end arm-addresses"),
// redo.txt ("address mode": decode here and refit the function), then the result file name. Undo is one step; back the project up first anyway.
//@category ICOM.ARM-Thumb
import ghidra.app.script.GhidraScript;
import ghidra.app.decompiler.*;
import ghidra.app.cmd.disassemble.*;
import ghidra.app.cmd.function.*;
import ghidra.program.model.address.*;
import ghidra.program.model.listing.*;
import ghidra.program.model.lang.*;
import java.io.*; import java.math.BigInteger; import java.nio.file.*; import java.util.*;
public class RepairCoverage extends GhidraScript {
  int named(){ int n=0; for(Function f:currentProgram.getFunctionManager().getFunctions(true)) if(!f.getName().startsWith("FUN_")&&!f.getName().startsWith("thunk_")) n++; return n; }
  long comments(){ long n=0; for(Address a: currentProgram.getListing().getCommentAddressIterator(currentProgram.getMemory(),true)) n++; return n; }
  public void run() throws Exception {
    String d=getScriptArgs()[0]; Listing L=currentProgram.getListing(); FunctionManager F=currentProgram.getFunctionManager();
    Register T=currentProgram.getRegister("TMode"); ProgramContext C=currentProgram.getProgramContext();
    println("BEFORE funcs "+F.getFunctionCount()+" named "+named()+" comments "+comments()+" symbols "+currentProgram.getSymbolTable().getNumSymbols()+" insns "+L.getNumInstructions());
    int spots=0; List<Address> armed=new ArrayList<>();
    for(String l:Files.readAllLines(Paths.get(d,"modes.txt"))){ String[] p=l.split(" "); Address a=toAddr(Long.parseLong(p[0],16)), b=toAddr(Long.parseLong(p[1],16));
      L.clearCodeUnits(a,b,false); C.setValue(T,a,b,BigInteger.ZERO); spots++;
      if(p.length>2) for(String s:p[2].split(",")){ Address x=toAddr(Long.parseLong(s,16)); if(L.getInstructionAt(x)==null) new ArmDisassembleCommand(x,null,false).applyTo(currentProgram); if(L.getInstructionAt(x)==null) println("NOARM "+x); armed.add(x); } }
    List<Function> made=new ArrayList<>(); int inside=0, fail=0;
    for(String l:Files.readAllLines(Paths.get(d,"entries.txt"))){ String[] p=l.split(" "); Address a=toAddr(Long.parseLong(p[0],16));
      if(F.getFunctionAt(a)!=null) continue;
      if(F.getFunctionContaining(a)!=null){ inside++; continue; }
      if(L.getInstructionAt(a)==null){ Data c=L.getDefinedDataContaining(a); if(c!=null){ println("DATA "+a+" "+c); fail++; continue; }
        new ArmDisassembleCommand(a,null,p[1].equals("1")).applyTo(currentProgram); }
      if(L.getInstructionAt(a)!=null && new CreateFunctionCmd(a).applyTo(currentProgram)) made.add(F.getFunctionAt(a)); else { fail++; println("NOFN "+a); } }
    // Known places whose first instruction was never decoded.
    int redone=0; Set<Function> fix=new HashSet<>();
    for(String l:Files.readAllLines(Paths.get(d,"redo.txt"))){ String[] p=l.split(" "); Address a=toAddr(Long.parseLong(p[0],16));
      if(L.getInstructionAt(a)==null && L.getDefinedDataContaining(a)==null){ new ArmDisassembleCommand(a,null,p[1].equals("1")).applyTo(currentProgram); redone++; }
      if(L.getInstructionAt(a)==null){ println("NOREDO "+a); continue; }
      Function f=F.getFunctionContaining(a); if(f==null){ Instruction q=L.getInstructionBefore(a); if(q!=null&&q.getFallThrough()!=null&&q.getFallThrough().equals(a)) f=F.getFunctionContaining(q.getMinAddress()); }
      if(f!=null) fix.add(f); else if(new CreateFunctionCmd(a).applyTo(currentProgram)) made.add(F.getFunctionAt(a)); }
    for(Address x:armed){ Function f=F.getFunctionContaining(x); if(f!=null) fix.add(f); }
    for(Function f:F.getFunctions(true)) if(f.getBody().getNumAddresses()<4 && L.getInstructionAt(f.getEntryPoint())!=null) fix.add(f);
    for(Function f:fix) CreateFunctionCmd.fixupFunctionBody(currentProgram,f,monitor);
    DecompInterface di=new DecompInterface(); di.openProgram(currentProgram); int ok=0,bad=0;
    try(PrintWriter w=new PrintWriter(d+"/"+getScriptArgs()[1])){ Set<Function> chk=new LinkedHashSet<>(made); chk.addAll(fix);
      for(Function f:chk){ DecompileResults r=di.decompileFunction(f,20,monitor); String s=r.getDecompiledFunction()==null?null:r.getDecompiledFunction().getC(); boolean b=s==null||s.contains("halt_baddata");
        if(b) bad++; else ok++; w.println(f.getEntryPoint()+"\t"+(made.contains(f)?"new":"fixed")+"\t"+f.getBody().getNumAddresses()+"\t"+(b?"BAD":"ok")); } }
    di.dispose();
    println("AFTER funcs "+F.getFunctionCount()+" named "+named()+" comments "+comments()+" symbols "+currentProgram.getSymbolTable().getNumSymbols()+" insns "+L.getNumInstructions());
    println("RESULT spots "+spots+" made "+made.size()+" inside "+inside+" fail "+fail+" redone "+redone+" bodies refitted "+fix.size()+" decompile ok "+ok+" bad "+bad);
  }
}
