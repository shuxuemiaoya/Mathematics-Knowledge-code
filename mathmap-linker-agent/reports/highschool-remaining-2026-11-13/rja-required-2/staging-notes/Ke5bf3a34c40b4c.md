---
id: "Ke5bf3a34c40b4c"
kind: "knowledge"
title: "1的 $n$ 次方根"
knowledge_number: 290
learning_objective: "理解1的 $n$ 次方根，掌握其对象、条件与推理结论。"
---

# 1的 $n$ 次方根

## 高中必修 第二册·人教A版数学

初中我们学过，1 的平方根为 $\pm1$ ，它们互为相反数。如何求 1 的 3 次方根，4 次方根……n 次方根？它们有什么性质呢？

我们知道开方是乘方的逆运算，为了探求1的 $n$ 次方根，需要先研究复数的乘方.

由复数乘法运算的三角表示知，若 $z_{1} = r_{1}(\cos \theta_{1} + \mathrm{i}\sin \theta_{1})$ ， $z_{2} = r_{2}\cdot (\cos \theta_{2}+$ isin $\theta_2)$ ，则 $z_{1}z_{2} = r_{1}r_{2}\left[\cos (\theta_{1} + \theta_{2}) + \mathrm{i}\sin (\theta_{1} + \theta_{2})\right]$ .这个结论可以推广到 $n(n\geqslant 2,n\in \mathbf{N})$ 个复数相乘的情况，即若 $z_{1} = r_{1}(\cos \theta_{1} + \mathrm{i}\sin \theta_{1})$ ， $z_{2} = r_{2}(\cos \theta_{2}+$ isin $\theta_2)$ ，…， $z_{n} = r_{n}(\cos \theta_{n} + \mathrm{i}\sin \theta_{n})$ ，则

$$
z _ {1} z _ {2} \dots z _ {n} = r _ {1} r _ {2} \dots r _ {n} \left[ \cos \left(\theta_ {1} + \theta_ {2} + \dots + \theta_ {n}\right) + \mathrm{i} \sin \left(\theta_ {1} + \theta_ {2} + \dots + \theta_ {n}\right) \right].
$$

特别地，如果 $z_{1}=z_{2}=\cdots=z_{n}=r(\cos\theta+\mathrm{i}\sin\theta)$ ，那么

$$
\left[ r (\cos \theta + \mathrm{i} \sin \theta) \right] ^ {n} = r ^ {n} (\cos n \theta + \mathrm{i} \sin n \theta).
$$

这就是说，复数的 $n$ （ $n \in \mathbf{N}^*$ ）次幂的模等于这个复数的模的 $n$ 次幂，它的辐角等于这个复数的辐角的 $n$ 倍，这个结论叫做棣莫弗定理.

类比复数乘法的几何意义，你能给出复数乘方的几何意义吗？

下面我们利用棣莫弗定理，探求1的3次方根，给出它们的几何解释，并探求它们的性质.

设 $z = \rho (\cos \varphi +\mathrm{i}\sin \varphi)$ $(\rho >0)$ 是1的3次方根，则 $z^3 = 1 = \cos 0 + \mathrm{i}\sin 0$ ，从而

$$
[ \rho (\cos \varphi + \mathrm{i} \sin \varphi) ] ^ {3} = \rho^ {3} (\cos 3 \varphi + \mathrm{i} \sin 3 \varphi) = \cos 0 + \mathrm{i} \sin 0.
$$

因为相等的复数的模相等，辐角可以相差 $2\pi$ 的整数倍，所以

$$
\left\{ \begin{array}{l} \rho^ {3} = 1, \\ 3 \varphi = 0 + 2 k \pi (k \in \mathbf {Z}), \end{array} \right.
$$

即

$$
\left\{ \begin{array}{l} \rho = 1, \\ \varphi = \frac {2 k \pi}{3} (k \in \mathbf {Z}). \end{array} \right.
$$

因此1的3次方根是 $\cos \frac{2k\pi}{3} +\mathrm{i}\sin \frac{2k\pi}{3}$ （ $k\in \mathbf{Z})$

根据三角函数的周期性可得，1 的 3 次方根为 $\omega_{k} = \cos \frac{2k\pi}{3} + \mathrm{i}\sin \frac{2k\pi}{3}$ ( $k = 0, 1, 2$ ), 即 $\omega_{0} = \cos 0 + \mathrm{i}\sin 0 = 1, \omega_{1} = \cos \frac{2\pi}{3} + \mathrm{i}\sin \frac{2\pi}{3} = -\frac{1}{2} + \frac{\sqrt{3}}{2}\mathrm{i}, \omega_{2} = \cos \frac{4\pi}{3} + \mathrm{i}\sin \frac{4\pi}{3} = -\frac{1}{2} - \frac{\sqrt{3}}{2}\mathrm{i}$ .

1的3次方根的几何意义是什么呢？

如图1，在复平面内，设 $\omega_0, \omega_1, \omega_2$ 对应的点分别为 $Z_0, Z_1, Z_2$ ，对应的向量分别为 $\overrightarrow{OZ_0}, \overrightarrow{OZ_1}, \overrightarrow{OZ_2}$ 。因为 $|\omega_0| = |\omega_1| = |\omega_2| = 1$ ，所以 $\omega_0, \omega_1, \omega_2$ 所对应的点 $Z_0, Z_1, Z_2$ 都在以原点 $O$ 为圆心的单位圆上。因为 $\omega_0, \omega_1, \omega_2$ 的辐角依次相差 $\frac{2\pi}{3}$ ，所以 $Z_0, Z_1, Z_2$ 是单位圆的三等分点（也可以看成单位圆的内接正三角形的顶点），且分点 $Z_0$ 恰为单位圆与实轴的正半轴的交点。

![](attachments/af/afe8a93bc417b24eef151f2fcf7e50dd90e6588012ad47e77bf04cae57b1a7df.jpg)  
图1

从 $\omega_{0}$ ， $\omega_{1}$ ， $\omega_{2}$ 对应的向量 $\overrightarrow{OZ_{0}}$ ， $\overrightarrow{OZ_{1}}$ ， $\overrightarrow{OZ_{2}}$ 来看，容易发现：将 $\overrightarrow{OZ_{0}}$ 绕原点 O 按逆时针方向旋转 $\frac{2\pi}{3}$ 得到 $\overrightarrow{OZ_{1}}$ ，再按逆时针方向旋转 $\frac{2\pi}{3}$ 得到 $\overrightarrow{OZ_{2}}$ ，继续按逆时针方向旋转 $\frac{2\pi}{3}$ 得到 $\overrightarrow{OZ_{0}}$ 。

我们还可以得到 1 的 3 次方根的一些性质：

(1) $(\omega_{k})^{3} = 1, |\omega_{k}| = 1$ ，其中 $k = 0, 1, 2$ ;

(2) $\omega_{1}$ 和 $\omega_{2}$ 互为共轭复数；

(3) $1 + \omega_{k} + \omega_{k}^{2} = 0 (k = 1, 2)$ .

你能证明这些性质吗？

类比上述研究方法，请你自己探求1的4次方根，5次方根……n次方根.你能解释它们的几何意义，并探求它们的性质吗？

## 所属组织

- [探究与发现 1 的 n 次方根](../%E7%9F%A5%E8%AF%86%E4%B8%B2%E8%81%94/%E4%BA%BA%E6%95%99A-%E5%BF%85%E4%BF%AE%E7%AC%AC%E4%BA%8C%E5%86%8C/%E7%AC%AC%E4%B8%83%E7%AB%A0%20%E5%A4%8D%E6%95%B0/%E6%8E%A2%E7%A9%B6%E4%B8%8E%E5%8F%91%E7%8E%B0%201%20%E7%9A%84%20n%20%E6%AC%A1%E6%96%B9%E6%A0%B9.md)

## 相关练习组织（范围关联）

- [第七章 复数](../%E9%A2%98%E5%9E%8B/%E6%8C%89%E7%AB%A0%E8%8A%82%E5%88%86%E7%B1%BB/%E4%BA%BA%E6%95%99A-%E5%BF%85%E4%BF%AE%E7%AC%AC%E4%BA%8C%E5%86%8C/%E7%AC%AC%E4%B8%83%E7%AB%A0%20%E5%A4%8D%E6%95%B0/%E7%AC%AC%E4%B8%83%E7%AB%A0%20%E5%A4%8D%E6%95%B0.md)
