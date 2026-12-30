/**
 * Pregunta a UPR FVX qué admite cada juego y lo imprime en columnas (no necesita ROMs).
 * Con la salida, hacer_caps.py escribe pokedex/rando_caps.json. Repetir al actualizar UPR FVX:
 *   javac -cp UPR-FVX.jar RandoCaps.java && java -cp UPR-FVX.jar:. RandoCaps > caps.tsv
 *   python hacer_caps.py caps.tsv
 */
import java.lang.reflect.*; import java.util.*;
public class RandoCaps {
  static final String[] M={"canChangeStaticPokemon","hasTotemPokemon","canAddPokemonToBossTrainers","canAddPokemonToImportantTrainers","canAddPokemonToRegularTrainers","canAddHeldItemsToBossTrainers","canAddHeldItemsToImportantTrainers","canAddHeldItemsToRegularTrainers","canGiveCustomMovesetsToBossTrainers","canGiveCustomMovesetsToImportantTrainers","canGiveCustomMovesetsToRegularTrainers","supportsFourStartingMoves","hasPhysicalSpecialSplit","hasShopSupport","canChangeShopSizes","hasTypeEffectivenessSupport","hasPokemonPaletteSupport","hasMoveTutors","hasTimeBasedEncounters","hasMegaEvolutions","supportsStarterHeldItems","hasStarterTypeTriangleSupport","canSetIntroPokemon","canGiveEverySpeciesOneEvolutionEach","canChangeTrainerText","hasEncounterLocations","hasMapIndices","isTMsReusable"};
  public static void main(String[] a) throws Exception {
    System.out.println("name\ttweaks\t"+String.join("\t",M));
    for(int g=1;g<=7;g++){
      Class<?> c=Class.forName("com.uprfvx.romio.romhandlers.Gen"+g+"RomHandler");
      Constructor<?> k=c.getConstructor(); 
      Field rf=c.getDeclaredField("roms"); rf.setAccessible(true);
      Object h0=k.newInstance();
      List<?> roms=(List<?>)rf.get(null);
      if(roms==null){ for(Method m:c.getDeclaredMethods()) if(m.getName().equals("loadROMInfo")){m.setAccessible(true);m.invoke(null);} roms=(List<?>)rf.get(null);}
      for(Object r:roms){
        Object h=k.newInstance(); Field ef=c.getDeclaredField("romEntry"); ef.setAccessible(true); ef.set(h,r);
        StringBuilder sb=new StringBuilder(r.getClass().getMethod("getName").invoke(r)+"\t");
        Method mt=c.getMethod("miscTweaksAvailable"); sb.append(mt.invoke(h));
        for(String m:M){ String v; try{v=(Boolean)c.getMethod(m).invoke(h)?"1":"0";}catch(Exception e){v="?";} sb.append("\t"+v);} 
        System.out.println(sb);
      }}
    
  }}
