// SPDX-License-Identifier: MPL-2.0
using System;
using System.IO;
using System.Linq;
using System.Security.Cryptography;

// Only the two exact configurations approved at build time are interchangeable.
// Preserve the existing prefix byte-for-byte, regardless of encoding or line endings.
sealed class Profile
{
    readonly string path;
    readonly byte[][] hashes = new byte[2][], tails = new byte[2][];
    public Profile(string file)
    {
        path = file;
        using (var reader = new BinaryReader(typeof(Profile).Assembly.GetManifestResourceStream("profile.bin")))
        {
            for (int i = 0; i < 2; i++)
            {
                hashes[i] = reader.ReadBytes(32);
                tails[i] = reader.ReadBytes(reader.ReadInt32());
            }
        }
    }
    int Identify(byte[] bytes)
    {
        using (var sha = SHA256.Create())
        {
            var h = sha.ComputeHash(bytes);
            for (int i = 0; i < 2; i++)
                if (h.SequenceEqual(hashes[i]))
                    return i;
        }
        throw new IOException("보정 계획과 config.txt가 다릅니다. 변경하지 않았습니다.");
    }
    byte[] Load()
    {
        if ((File.GetAttributes(path) & FileAttributes.ReparsePoint) != 0)
            throw new IOException("config.txt가 링크입니다. 변경하지 않았습니다.");
        return File.ReadAllBytes(path);
    }
    public int Read(bool change)
    {
        byte[] before = Load();
        int current = Identify(before);
        if (!change)
            return current;
        int next = 1 - current;
        var target = before.Take(before.Length - tails[current].Length).Concat(tails[next]).ToArray();
        if (Identify(target) != next)
            throw new IOException("앱의 보정 정보가 올바르지 않습니다. 변경하지 않았습니다.");
        string tmp = path + "." + Guid.NewGuid().ToString("N") + ".tmp";
        try
        {
            using (var stream = new FileStream(tmp, FileMode.CreateNew, FileAccess.Write, FileShare.None))
            {
                stream.Write(target, 0, target.Length);
                stream.Flush(true);
            }
            if (!Load().SequenceEqual(before))
                throw new IOException("다른 프로그램이 config.txt를 편집했습니다. 변경하지 않았습니다.");
            File.Replace(tmp, path, null);
        }
        finally
        {
            // ReplaceFile can fail after removing the original; then tmp is the only copy.
            // A failed cleanup must not hide the original error.
            try
            {
                if (File.Exists(path))
                    File.Delete(tmp);
            }
            catch (IOException) { }
            catch (UnauthorizedAccessException) { }
        }
        if (Identify(Load()) != next)
            throw new IOException("저장한 뒤 다시 읽은 내용이 다릅니다. config.txt를 확인하세요.");
        return next;
    }
}
