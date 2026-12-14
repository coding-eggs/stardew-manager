using System;
using System.Reflection;

namespace HarmonyLib;

public class Harmony
{
    public Harmony(string id) => throw new NotSupportedException();
    public MethodInfo Patch(MethodBase original, HarmonyMethod? prefix = null,
        HarmonyMethod? postfix = null, HarmonyMethod? transpiler = null,
        HarmonyMethod? finalizer = null) => throw new NotSupportedException();
}

public class HarmonyMethod
{
    public HarmonyMethod(Type methodType, string methodName, Type[]? argumentTypes = null)
        => throw new NotSupportedException();
}

public static class AccessTools
{
    public static MethodInfo Method(Type type, string name, Type[]? parameters = null,
        Type[]? generics = null) => throw new NotSupportedException();
}

public class CodeInstruction
{
    public object? operand;
}

public static class CodeInstructionExtensions
{
    public static bool Calls(this CodeInstruction instruction, MethodInfo method)
        => throw new NotSupportedException();
}
